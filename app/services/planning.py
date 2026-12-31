from __future__ import annotations

import secrets
from datetime import date, datetime, time, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from ..config import now, settings
from ..models import (
    CLEAN,
    DUTY,
    Assignment,
    AssignmentEvent,
    Department,
    Notice,
    Office,
    Person,
    PersonUnavailable,
    PriorityCredit,
    Rotation,
    RotationMember,
    Slot,
    SwapIOU,
)
from .calendar import CalendarResolver
from .notify import schedule_notices

DEFAULT_POLICIES = [
    (DUTY, 2, "wecom", True, "15:00"),
    (DUTY, 2, "sms", False, "15:00"),
    (DUTY, 1, "wecom", True, "15:00"),
    (DUTY, 1, "sms", False, "15:00"),
    (CLEAN, 2, "wecom", True, "15:00"),
    (CLEAN, 2, "sms", False, "15:00"),
    (CLEAN, 1, "wecom", True, "15:00"),
    (CLEAN, 1, "sms", False, "15:00"),
]


def ensure_policies(db: Session, department_id: int) -> None:
    from ..models import NotifyPolicy

    existing = {
        (p.duty_type, p.stage, p.channel)
        for p in db.scalars(
            select(NotifyPolicy).where(NotifyPolicy.department_id == department_id)
        ).all()
    }
    for duty_type, lead_days, channel, enabled, send_time in DEFAULT_POLICIES:
        stage = f"d{lead_days}"
        if (duty_type, stage, channel) in existing:
            continue
        db.add(
            NotifyPolicy(
                department_id=department_id,
                duty_type=duty_type,
                stage=stage,
                channel=channel,
                enabled=enabled,
                send_time=send_time,
                lead_days=lead_days,
            )
        )
    db.flush()


def _get_or_create_rotation(
    db: Session, department_id: int, duty_type: str, office_id: int | None
) -> Rotation:
    stmt = select(Rotation).where(
        Rotation.department_id == department_id, Rotation.duty_type == duty_type
    )
    stmt = stmt.where(
        Rotation.office_id.is_(None) if office_id is None else Rotation.office_id == office_id
    )
    rotation = db.scalar(stmt)
    if rotation is None:
        rotation = Rotation(
            department_id=department_id, duty_type=duty_type, office_id=office_id, cursor=0
        )
        db.add(rotation)
        db.flush()
    return rotation


def _sync_members(db: Session, rotation: Rotation, people: list[Person]) -> None:
    members = db.scalars(
        select(RotationMember).where(RotationMember.rotation_id == rotation.id)
    ).all()
    by_person = {m.person_id: m for m in members}
    valid = {p.id for p in people}
    max_order = max((m.sort_order for m in members), default=0)
    for person in people:
        member = by_person.get(person.id)
        if member:
            member.active = True
        else:
            max_order += 10
            db.add(
                RotationMember(
                    rotation_id=rotation.id,
                    person_id=person.id,
                    sort_order=person.sort_order or max_order,
                    active=True,
                )
            )
    for member in members:
        if member.person_id not in valid:
            member.active = False
    db.flush()


def ensure_rotations(db: Session, department_id: int) -> None:
    people = db.scalars(
        select(Person)
        .where(Person.department_id == department_id, Person.active.is_(True))
        .order_by(Person.sort_order, Person.id)
    ).all()

    duty_rotation = _get_or_create_rotation(db, department_id, DUTY, None)
    _sync_members(db, duty_rotation, people)

    offices = db.scalars(
        select(Office).where(
            Office.department_id == department_id, Office.active.is_(True)
        )
    ).all()
    for office in offices:
        rotation = _get_or_create_rotation(db, department_id, CLEAN, office.id)
        _sync_members(db, rotation, [p for p in people if p.office_id == office.id])
    db.flush()


def deadline_for(slot: Slot) -> datetime:
    if slot.duty_type == DUTY:
        return datetime.combine(slot.day - timedelta(days=1), time(22, 0))
    return datetime.combine(slot.day, time(7, 30))


def is_available(db: Session, person_id: int, day: date) -> bool:
    count = db.scalar(
        select(func.count())
        .select_from(PersonUnavailable)
        .where(
            PersonUnavailable.person_id == person_id,
            PersonUnavailable.start_day <= day,
            PersonUnavailable.end_day >= day,
        )
    )
    return not count


def has_conflict(
    db: Session, person_id: int, day: date, exclude_assignment_id: int | None = None
) -> bool:
    stmt = (
        select(func.count())
        .select_from(Assignment)
        .join(Slot, Slot.id == Assignment.slot_id)
        .where(
            Assignment.person_id == person_id,
            Slot.day == day,
            Assignment.status.in_(("pending", "confirmed", "auto_accepted")),
        )
    )
    if exclude_assignment_id:
        stmt = stmt.where(Assignment.id != exclude_assignment_id)
    return bool(db.scalar(stmt))


def _person_ok(
    db: Session,
    slot: Slot,
    person: Person,
    member_person_ids: set[int] | None = None,
) -> bool:
    if not person or not person.active:
        return False
    if member_person_ids is not None and person.id not in member_person_ids:
        return False
    if slot.duty_type == CLEAN and person.office_id != slot.office_id:
        return False
    if not is_available(db, person.id, slot.day):
        return False
    if has_conflict(db, person.id, slot.day):
        return False
    return True


def grant_debt_credit(
    db: Session,
    person_id: int,
    duty_type: str,
    office_id: int | None,
    count: int = 1,
    reason: str = "欠班补偿",
) -> None:
    """记一次欠班：之后出现空位时优先补给该人员，先欠先补。"""
    if count <= 0:
        return
    credit = db.scalar(
        select(PriorityCredit).where(
            PriorityCredit.person_id == person_id,
            PriorityCredit.duty_type == duty_type,
            PriorityCredit.office_id.is_(None)
            if office_id is None
            else PriorityCredit.office_id == office_id,
            PriorityCredit.remaining > 0,
            PriorityCredit.expires_at > now(),
        )
    )
    if credit is not None:
        credit.remaining += count
        return
    db.add(
        PriorityCredit(
            person_id=person_id,
            duty_type=duty_type,
            office_id=office_id,
            remaining=count,
            expires_at=now() + timedelta(days=3650),
            reason=reason,
        )
    )


def create_assignment(
    db: Session,
    slot: Slot,
    person: Person,
    source: str,
    requires_explicit: bool = False,
    parent: Assignment | None = None,
) -> Assignment:
    deadline = deadline_for(slot)
    if requires_explicit:
        deadline = now() + timedelta(minutes=settings.handoff_confirm_minutes)
    elif deadline < now():
        deadline = now() + timedelta(hours=2)

    assignment = Assignment(
        slot_id=slot.id,
        person_id=person.id,
        status="pending",
        token=secrets.token_urlsafe(settings.h5_token_bytes),
        source=source,
        requires_explicit=requires_explicit,
        parent_assignment_id=parent.id if parent else None,
        deadline=deadline,
    )
    db.add(assignment)
    db.flush()
    slot.current_assignment_id = assignment.id
    slot.status = "filled"
    db.add(
        AssignmentEvent(
            assignment_id=assignment.id,
            event_type="created",
            actor_person_id=parent.person_id if parent else None,
            detail=f"source={source}",
        )
    )
    schedule_notices(db, assignment, slot, person, immediate=requires_explicit)
    db.flush()
    return assignment


def _advance_cursor_for(rotation: Rotation, members: list[RotationMember], person_id: int) -> None:
    if not members:
        return
    index = next((i for i, m in enumerate(members) if m.person_id == person_id), None)
    if index is None:
        return
    if index >= rotation.cursor:
        rotation.cursor = (index + 1) % len(members)


def _assign_priority(
    db: Session,
    slot: Slot,
    members: list[RotationMember],
    member_ids: set[int],
) -> Assignment | None:
    stmt = select(PriorityCredit).where(
        PriorityCredit.duty_type == slot.duty_type,
        PriorityCredit.remaining > 0,
        PriorityCredit.expires_at > now(),
    )
    stmt = stmt.where(
        PriorityCredit.office_id.is_(None)
        if slot.office_id is None
        else PriorityCredit.office_id == slot.office_id
    )
    credits = db.scalars(
        stmt.order_by(PriorityCredit.created_at, PriorityCredit.id)
    ).all()
    for credit in credits:
        person = db.get(Person, credit.person_id)
        if not _person_ok(db, slot, person, member_ids):
            continue
        assignment = create_assignment(db, slot, person, "priority")
        credit.remaining -= 1
        rotation = db.get(Rotation, slot.rotation_id)
        _advance_cursor_for(rotation, members, person.id)
        return assignment
    return None


def _assign_from_rotation(
    db: Session, slot: Slot, members: list[RotationMember]
) -> Assignment | None:
    rotation = db.get(Rotation, slot.rotation_id)
    if not members:
        return None
    count = len(members)
    member_ids = {m.person_id for m in members if m.active}

    # 手动多排过的人员，轮到其值班时跳过；欠班次数可累计
    rotation.cursor = rotation.cursor % count
    for _ in range(count):
        member = members[rotation.cursor]
        if not member.active or member.skip_credits <= 0:
            break
        member.skip_credits -= 1
        rotation.cursor = (rotation.cursor + 1) % count

    for offset in range(count):
        index = (rotation.cursor + offset) % count
        member = members[index]
        if not member.active:
            continue
        person = db.get(Person, member.person_id)
        if not _person_ok(db, slot, person, member_ids):
            continue

        stmt = select(SwapIOU).where(
            SwapIOU.department_id == slot.department_id,
            SwapIOU.duty_type == slot.duty_type,
            SwapIOU.to_person_id == person.id,
            SwapIOU.status == "open",
        )
        stmt = stmt.where(
            SwapIOU.office_id.is_(None)
            if slot.office_id is None
            else SwapIOU.office_id == slot.office_id
        )
        iou = db.scalar(stmt.order_by(SwapIOU.created_at))
        if iou:
            if iou.expires_at and iou.expires_at < now():
                iou.status = "cancelled"
                iou = None
            else:
                debtor = db.get(Person, iou.from_person_id)
                if _person_ok(db, slot, debtor, member_ids):
                    assignment = create_assignment(db, slot, debtor, "iou")
                    iou.status = "used"
                    iou.remaining = 0
                    rotation.cursor = (index + 1) % count
                    return assignment
                iou.status = "cancelled"

        assignment = create_assignment(db, slot, person, "rotation")
        rotation.cursor = (index + 1) % count
        return assignment
    return None


def assign_slot(db: Session, slot: Slot) -> Assignment | None:
    if slot.current_assignment_id:
        return None
    members = db.scalars(
        select(RotationMember)
        .where(RotationMember.rotation_id == slot.rotation_id)
        .order_by(RotationMember.sort_order, RotationMember.id)
    ).all()
    assignment = _assign_priority(
        db, slot, members, {m.person_id for m in members if m.active}
    )
    if assignment:
        return assignment
    assignment = _assign_from_rotation(db, slot, members)
    if assignment is None:
        slot.status = "unfilled"
    return assignment


def eligible_people(
    db: Session,
    slot: Slot,
    exclude_person_id: int | None = None,
    exclude_assignment_id: int | None = None,
) -> list[Person]:
    stmt = select(Person).where(Person.active.is_(True))
    if slot.duty_type == DUTY:
        stmt = stmt.where(Person.department_id == slot.department_id)
    else:
        stmt = stmt.where(Person.office_id == slot.office_id)
    people = db.scalars(stmt.order_by(Person.sort_order, Person.id)).all()
    result = []
    for person in people:
        if exclude_person_id and person.id == exclude_person_id:
            continue
        if not is_available(db, person.id, slot.day):
            continue
        if has_conflict(db, person.id, slot.day, exclude_assignment_id):
            continue
        result.append(person)
    return result


def _get_or_create_slot(
    db: Session,
    department_id: int,
    duty_type: str,
    office_id: int | None,
    rotation_id: int,
    day: date,
    reopen_manual: bool = True,
) -> tuple[Slot, str, int | None]:
    stmt = select(Slot).where(
        Slot.department_id == department_id,
        Slot.duty_type == duty_type,
        Slot.day == day,
    )
    stmt = stmt.where(
        Slot.office_id.is_(None) if office_id is None else Slot.office_id == office_id
    )
    slot = db.scalar(stmt)
    if slot is None:
        slot = Slot(
            department_id=department_id,
            duty_type=duty_type,
            office_id=office_id,
            rotation_id=rotation_id,
            day=day,
            capacity=1,
            status="open",
        )
        db.add(slot)
        db.flush()
        return slot, "created", None
    if slot.status == "cancelled_calendar" or (
        reopen_manual and slot.status in ("cancelled", "deleted")
    ):
        # 日历取消的班次在当天重新需要值班/值日时恢复；
        # 手动取消 / 删除的班次只在“生成排班”时按轮转重新指派
        restored_person_id = None
        if slot.status == "cancelled_calendar":
            restored_person_id = db.scalar(
                select(Assignment.person_id)
                .where(
                    Assignment.slot_id == slot.id,
                    Assignment.status == "cancelled",
                    Assignment.note == "日历变更，自动取消",
                )
                .order_by(Assignment.id.desc())
            )
        slot.status = "open"
        slot.current_assignment_id = None
        return slot, "reopened", restored_person_id
    return slot, "existing", None


def _cancel_slot_for_calendar(db: Session, slot: Slot) -> None:
    if slot.current_assignment_id:
        assignment = db.get(Assignment, slot.current_assignment_id)
        if assignment:
            assignment.status = "cancelled"
            assignment.note = "日历变更，自动取消"
            db.add(
                AssignmentEvent(
                    assignment_id=assignment.id,
                    event_type="cancelled_by_calendar",
                )
            )
    slot.current_assignment_id = None
    slot.status = "cancelled_calendar"


def _sync_day_slots(
    db: Session,
    department_id: int,
    day: date,
    is_duty: bool,
    is_clean: bool,
    office_ids: set[int],
) -> int:
    """日历变化后，取消当天不该存在的班次（只取消，不物理删除）。返回取消数量。"""
    slots = db.scalars(
        select(Slot).where(Slot.department_id == department_id, Slot.day == day)
    ).all()
    cancelled = 0
    for slot in slots:
        if slot.status == "deleted":
            continue
        valid = False
        if slot.duty_type == DUTY:
            valid = is_duty
        elif slot.duty_type == CLEAN:
            valid = is_clean and slot.office_id in office_ids
        if not valid and slot.status not in ("cancelled", "cancelled_calendar"):
            _cancel_slot_for_calendar(db, slot)
            cancelled += 1
    return cancelled


def _restore_or_assign(
    db: Session, slot: Slot, person_id: int | None
) -> Assignment | None:
    """恢复被日历取消的班次时优先还给原人员，原人员不可用时再按轮转补人。"""
    if person_id:
        person = db.get(Person, person_id)
        if person is not None and _person_ok(db, slot, person):
            return create_assignment(db, slot, person, "rotation")
    return assign_slot(db, slot)


def sync_calendar_days(
    db: Session, department_id: int, start: date, end: date
) -> dict[str, int]:
    """日历调整后同步班次：取消不再适用的班次，恢复重新需要的班次并指派人员。

    只恢复因日历取消的班次；手动取消 / 删除的班次仍需要点“生成排班”才会重新指派。
    """
    if end < start:
        return {"created": 0, "restored": 0, "assigned": 0, "unfilled": 0, "cancelled": 0}
    return generate_slots(db, department_id, start, end, reopen_manual=False)


def generate_slots(
    db: Session, department_id: int, start: date, end: date, reopen_manual: bool = True
) -> dict[str, int]:
    department = db.get(Department, department_id)
    if department is None:
        raise ValueError("部门不存在")
    today = now().date()
    if start < today:
        start = today
    if end < start:
        return {"created": 0, "restored": 0, "assigned": 0, "unfilled": 0, "cancelled": 0}

    ensure_rotations(db, department_id)
    ensure_policies(db, department_id)
    resolver = CalendarResolver(db, department_id, start, end)

    duty_rotation = db.scalar(
        select(Rotation).where(
            Rotation.department_id == department_id,
            Rotation.duty_type == DUTY,
            Rotation.office_id.is_(None),
        )
    )
    offices = db.scalars(
        select(Office).where(
            Office.department_id == department_id, Office.active.is_(True)
        )
    ).all()
    clean_rotations = {
        rot.office_id: rot
        for rot in db.scalars(
            select(Rotation).where(
                Rotation.department_id == department_id, Rotation.duty_type == CLEAN
            )
        ).all()
    }

    stats = {"created": 0, "restored": 0, "assigned": 0, "unfilled": 0, "cancelled": 0}
    office_ids = {office.id for office in offices}
    day = start
    while day <= end:
        duty_today = resolver.is_duty(day)
        clean_today = resolver.is_clean(day)
        stats["cancelled"] += _sync_day_slots(
            db, department_id, day, duty_today, clean_today, office_ids
        )
        if duty_today and duty_rotation:
            slot, state, restored_person_id = _get_or_create_slot(
                db, department_id, DUTY, None, duty_rotation.id, day, reopen_manual
            )
            if state == "created":
                stats["created"] += 1
            elif state == "reopened":
                stats["restored"] += 1
            if not slot.current_assignment_id and slot.status in ("open", "unfilled"):
                assignment = _restore_or_assign(db, slot, restored_person_id)
                stats["assigned" if assignment else "unfilled"] += 1
        if clean_today:
            for office in offices:
                rotation = clean_rotations.get(office.id)
                if rotation is None:
                    continue
                slot, state, restored_person_id = _get_or_create_slot(
                    db, department_id, CLEAN, office.id, rotation.id, day, reopen_manual
                )
                if state == "created":
                    stats["created"] += 1
                elif state == "reopened":
                    stats["restored"] += 1
                if not slot.current_assignment_id and slot.status in ("open", "unfilled"):
                    assignment = _restore_or_assign(db, slot, restored_person_id)
                    stats["assigned" if assignment else "unfilled"] += 1
        day += timedelta(days=1)

    db.commit()
    return stats


def delete_slots(db: Session, department_id: int, slot_ids: list[int]) -> int:
    """删除班次（软删除班次本身，避免后台重新生成；同时清理分配与通知记录）。"""
    if not slot_ids:
        return 0
    slots = db.scalars(
        select(Slot).where(
            Slot.department_id == department_id, Slot.id.in_(slot_ids)
        )
    ).all()
    removed = 0
    for slot in slots:
        if slot.status == "deleted":
            continue
        assignment_ids = list(
            db.scalars(select(Assignment.id).where(Assignment.slot_id == slot.id)).all()
        )
        if assignment_ids:
            # 先解除引用，避免外键约束阻止删除
            db.execute(
                update(SwapIOU)
                .where(SwapIOU.assignment_id.in_(assignment_ids))
                .values(assignment_id=None)
            )
            db.execute(
                update(Assignment)
                .where(Assignment.parent_assignment_id.in_(assignment_ids))
                .values(parent_assignment_id=None)
            )
            db.execute(
                delete(Notice).where(Notice.assignment_id.in_(assignment_ids))
            )
            db.execute(
                delete(AssignmentEvent).where(
                    AssignmentEvent.assignment_id.in_(assignment_ids)
                )
            )
            db.execute(delete(Assignment).where(Assignment.id.in_(assignment_ids)))
        slot.current_assignment_id = None
        slot.status = "deleted"
        removed += 1
    db.flush()
    return removed


def replan_future(
    db: Session, department_id: int, start: date, end: date
) -> dict[str, int]:
    """按人员当前轮转顺序重排未来班次。

    仅撤销尚未确认的轮值分配（已确认 / 默认接受的班次不受影响），
    重置轮转游标后按新顺序重新分配。
    """
    today = now().date()
    if start < today:
        start = today
    empty = {
        "cleared": 0,
        "created": 0,
        "restored": 0,
        "assigned": 0,
        "unfilled": 0,
        "cancelled": 0,
    }
    if end < start:
        return empty

    slots = db.scalars(
        select(Slot)
        .join(Assignment, Assignment.id == Slot.current_assignment_id)
        .where(
            Slot.department_id == department_id,
            Slot.day >= start,
            Slot.day <= end,
            Assignment.status == "pending",
            Assignment.source == "rotation",
        )
        .order_by(Slot.day)
    ).all()
    cleared = 0
    for slot in slots:
        assignment = db.get(Assignment, slot.current_assignment_id)
        if assignment is None:
            continue
        assignment.status = "cancelled"
        assignment.note = "按人员新顺序重排"
        db.execute(
            delete(Notice).where(Notice.assignment_id == assignment.id)
        )
        db.add(
            AssignmentEvent(
                assignment_id=assignment.id, event_type="replanned_by_admin"
            )
        )
        slot.current_assignment_id = None
        slot.status = "open"
        cleared += 1

    for rotation in db.scalars(
        select(Rotation).where(Rotation.department_id == department_id)
    ).all():
        rotation.cursor = 0
        db.execute(
            update(RotationMember)
            .where(RotationMember.rotation_id == rotation.id)
            .values(skip_credits=0)
        )
    db.flush()

    stats = generate_slots(db, department_id, start, end)
    return {"cleared": cleared, **stats}


def reset_department_schedule(
    db: Session, department_id: int, include_unavailable: bool = True
) -> dict[str, int]:
    """清空部门排班及派生数据，轮转光标归零。

    删除：全部班次与分配（含历史）、通知、操作记录、换班欠班、返岗优先额度；
    可选删除出差/请假登记。保留人员、办公室、日历、排班规则与通知配置。
    """
    department = db.get(Department, department_id)
    if department is None:
        raise ValueError("部门不存在")

    slot_ids = select(Slot.id).where(Slot.department_id == department_id)
    assignment_ids = select(Assignment.id).where(Assignment.slot_id.in_(slot_ids))
    person_ids = select(Person.id).where(Person.department_id == department_id)
    rotation_ids = select(Rotation.id).where(Rotation.department_id == department_id)

    # 先断开互换记录与父子引用，避免外键约束阻止删除
    db.execute(
        update(SwapIOU)
        .where(SwapIOU.assignment_id.in_(assignment_ids))
        .values(assignment_id=None)
    )
    db.execute(
        update(Assignment)
        .where(Assignment.slot_id.in_(slot_ids))
        .values(parent_assignment_id=None)
    )
    notices = db.execute(
        delete(Notice).where(Notice.assignment_id.in_(assignment_ids))
    ).rowcount
    events = db.execute(
        delete(AssignmentEvent).where(AssignmentEvent.assignment_id.in_(assignment_ids))
    ).rowcount
    assignments = db.execute(
        delete(Assignment).where(Assignment.slot_id.in_(slot_ids))
    ).rowcount
    db.execute(
        update(Slot)
        .where(Slot.department_id == department_id)
        .values(current_assignment_id=None)
    )
    slots = db.execute(delete(Slot).where(Slot.department_id == department_id)).rowcount
    ious = db.execute(
        delete(SwapIOU).where(SwapIOU.department_id == department_id)
    ).rowcount
    credits = db.execute(
        delete(PriorityCredit).where(PriorityCredit.person_id.in_(person_ids))
    ).rowcount
    unavailable = 0
    if include_unavailable:
        unavailable = db.execute(
            delete(PersonUnavailable).where(PersonUnavailable.person_id.in_(person_ids))
        ).rowcount

    db.execute(
        update(Rotation)
        .where(Rotation.department_id == department_id)
        .values(cursor=0)
    )
    db.execute(
        update(RotationMember)
        .where(RotationMember.rotation_id.in_(rotation_ids))
        .values(skip_credits=0)
    )
    db.execute(
        update(Person)
        .where(Person.department_id == department_id)
        .values(decline_streak=0)
    )
    db.flush()
    return {
        "slots": slots,
        "assignments": assignments,
        "notices": notices,
        "events": events,
        "ious": ious,
        "credits": credits,
        "unavailable": unavailable,
    }


def _swap_rotation_turn(
    db: Session, slot: Slot, old: Assignment | None, person: Person
) -> bool:
    """把新人员下一个到期的轮值班次让给被替换的人员。

    优先处理"提前值班"：新人员提前值了，其本轮后续班次顺延给被替换的人，
    这样本轮人人各值一次，不必等到下一轮再补偿。
    """
    if old is None or old.person_id == person.id:
        return False
    if old.source != "rotation":
        return False
    old_person = db.get(Person, old.person_id)
    if old_person is None:
        return False

    candidates = db.scalars(
        select(Slot)
        .join(Assignment, Assignment.id == Slot.current_assignment_id)
        .where(
            Slot.rotation_id == slot.rotation_id,
            Slot.day > slot.day,
            Slot.status != "deleted",
            Assignment.person_id == person.id,
            Assignment.status == "pending",
            Assignment.source == "rotation",
        )
        .order_by(Slot.day)
    ).all()
    for candidate in candidates:
        if not _person_ok(db, candidate, old_person):
            continue
        replaced = db.get(Assignment, candidate.current_assignment_id)
        replaced.status = "cancelled"
        replaced.note = "手动调整后顺延给被替换人员"
        db.execute(delete(Notice).where(Notice.assignment_id == replaced.id))
        db.add(
            AssignmentEvent(
                assignment_id=replaced.id,
                event_type="cancelled_by_admin",
                detail="rotation_turn_swap",
            )
        )
        candidate.current_assignment_id = None
        candidate.status = "open"
        db.flush()
        create_assignment(db, candidate, old_person, "rotation")
        return True
    return False


def reassign_slot(
    db: Session, slot: Slot, person_id: int, actor: str = "admin"
) -> tuple[Assignment | None, str]:
    person = db.get(Person, person_id)
    if person is None or not person.active:
        return None, "人员不存在或已停用"
    if slot.duty_type == CLEAN and person.office_id != slot.office_id:
        return None, "值日只能选择本办公室人员"
    if slot.duty_type == DUTY and person.department_id != slot.department_id:
        return None, "值班只能选择本部门人员"
    if not is_available(db, person.id, slot.day):
        return None, "该人员当天已登记出差/请假"
    if has_conflict(db, person.id, slot.day, slot.current_assignment_id):
        return None, "该人员当天已有其他班次"

    previous: Assignment | None = None
    if slot.current_assignment_id:
        previous = db.get(Assignment, slot.current_assignment_id)
        if previous:
            previous.status = "cancelled"
            previous.note = f"{actor}手工调整"
            db.add(
                AssignmentEvent(
                    assignment_id=previous.id,
                    event_type="cancelled_by_admin",
                    detail=f"actor={actor}",
                )
            )
    assignment = create_assignment(db, slot, person, "admin")
    db.add(
        AssignmentEvent(
            assignment_id=assignment.id,
            event_type="admin_reassigned",
            detail=f"actor={actor}",
        )
    )
    # 手动调整后维持轮转公平：提前值班的人本轮跳过，已值过又补值的人记欠班
    if previous is not None and previous.person_id == person.id:
        pass  # 没有换人，轮次不变
    elif previous is not None and previous.source != "rotation":
        pass  # 原本不是轮值班次，不涉及轮转公平
    elif slot.day < now().date():
        pass  # 历史班次只做记录，不再调整未来轮转
    elif not _swap_rotation_turn(db, slot, previous, person):
        # 无法等额互换时，给被替换的人记欠班，之后优先补回
        grant_debt_credit(
            db,
            previous.person_id,
            slot.duty_type,
            slot.office_id,
            reason="调整补班优先",
        )
    db.commit()
    return assignment, ""


def mark_unavailable(
    db: Session,
    department_id: int,
    person_ids: list[int],
    start: date,
    end: date,
    kind: str,
    note: str = "",
    reassign: bool = True,
) -> dict[str, int]:
    """登记出差/请假；可选重排受影响班次，并为出差人员生成返岗优先额度。"""
    if not person_ids:
        return {"people": 0, "reassigned": 0, "unfilled": 0, "credits": 0}
    for person_id in person_ids:
        db.add(
            PersonUnavailable(
                person_id=person_id,
                start_day=start,
                end_day=end,
                kind=kind,
                note=note,
            )
        )
    db.flush()

    reassigned = 0
    unfilled = 0
    credit_counts: dict[tuple[int, str, int | None], int] = {}

    if reassign:
        affected = db.scalars(
            select(Slot)
            .join(Assignment, Assignment.id == Slot.current_assignment_id)
            .where(
                Slot.department_id == department_id,
                Slot.day >= start,
                Slot.day <= end,
                Assignment.person_id.in_(person_ids),
                Assignment.status.in_(("pending", "confirmed", "auto_accepted")),
            )
        ).all()
        for slot in affected:
            assignment = db.get(Assignment, slot.current_assignment_id)
            if assignment is None:
                continue
            assignment.status = "cancelled"
            assignment.note = f"因{kind}自动重排"
            db.add(
                AssignmentEvent(
                    assignment_id=assignment.id,
                    event_type="cancelled_unavailable",
                    detail=f"kind={kind}",
                )
            )
            slot.current_assignment_id = None
            slot.status = "open"
            db.flush()
            new_assignment = assign_slot(db, slot)
            if new_assignment:
                reassigned += 1
            else:
                unfilled += 1
            key = (assignment.person_id, slot.duty_type, slot.office_id)
            credit_counts[key] = credit_counts.get(key, 0) + 1

    credits = 0
    for (person_id, duty_type, office_id), count in credit_counts.items():
        grant_debt_credit(
            db,
            person_id,
            duty_type,
            office_id,
            count=count,
            reason="出差返岗优先" if kind == "trip" else "请假补班优先",
        )
        credits += count

    db.commit()
    return {
        "people": len(person_ids),
        "reassigned": reassigned,
        "unfilled": unfilled,
        "credits": credits,
    }
