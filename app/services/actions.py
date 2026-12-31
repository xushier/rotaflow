from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import now
from ..models import (
    Assignment,
    AssignmentEvent,
    Person,
    Rotation,
    RotationMember,
    Slot,
    SwapIOU,
)
from .notify import schedule_notices
from .planning import (
    create_assignment,
    eligible_people,
    grant_debt_credit,
    has_conflict,
    is_available,
)


def event(db: Session, assignment_id: int, event_type: str, detail: str = "", actor: int | None = None) -> None:
    db.add(
        AssignmentEvent(
            assignment_id=assignment_id,
            event_type=event_type,
            actor_person_id=actor,
            detail=detail,
        )
    )


def get_by_token(db: Session, token: str) -> Assignment | None:
    return db.scalar(select(Assignment).where(Assignment.token == token))


def open_link(db: Session, assignment: Assignment) -> None:
    if assignment.link_opened_at is None:
        assignment.link_opened_at = now()
        event(db, assignment.id, "link_opened", actor=assignment.person_id)
        db.commit()


def _consume_iou_next_slot(db: Session, iou: SwapIOU, current_slot: Slot) -> None:
    """换班确认后，把接手人下一次同类型班次直接转给发起人。"""
    stmt = (
        select(Slot)
        .join(Assignment, Assignment.id == Slot.current_assignment_id)
        .where(
            Slot.department_id == current_slot.department_id,
            Slot.duty_type == current_slot.duty_type,
            Slot.day > current_slot.day,
            Assignment.person_id == iou.to_person_id,
            Assignment.status == "pending",
        )
    )
    if current_slot.office_id is None:
        stmt = stmt.where(Slot.office_id.is_(None))
    else:
        stmt = stmt.where(Slot.office_id == current_slot.office_id)
    next_slot = db.scalar(stmt.order_by(Slot.day))
    if next_slot is None:
        return
    debtor = db.get(Person, iou.from_person_id)
    if debtor is None or not debtor.active:
        return
    if not is_available(db, debtor.id, next_slot.day):
        return
    current = db.get(Assignment, next_slot.current_assignment_id)
    if current:
        current.status = "cancelled"
        current.note = "换班履约，转给发起人"
        event(db, current.id, "iou_transferred", detail=f"iou={iou.id}")
    next_slot.current_assignment_id = None
    next_slot.status = "open"
    create_assignment(db, next_slot, debtor, "iou")
    iou.status = "used"
    iou.remaining = 0


def confirm(db: Session, token: str) -> tuple[bool, str]:
    assignment = get_by_token(db, token)
    if assignment is None:
        return False, "链接无效"
    if assignment.status == "confirmed":
        return True, "已确认，无需重复操作"
    if assignment.status != "pending":
        return False, "该班次已处理，无法再确认"
    assignment.status = "confirmed"
    assignment.confirmed_at = now()
    person = db.get(Person, assignment.person_id)
    if person is not None:
        person.decline_streak = 0
    event(db, assignment.id, "confirmed", actor=assignment.person_id)
    if assignment.source == "swap":
        iou = db.scalar(
            select(SwapIOU).where(
                SwapIOU.assignment_id == assignment.id, SwapIOU.status == "pending"
            )
        )
        if iou:
            iou.status = "open"
            event(db, assignment.id, "iou_activated", detail=f"iou={iou.id}")
            _consume_iou_next_slot(db, iou, db.get(Slot, assignment.slot_id))
    if assignment.parent_assignment_id:
        event(
            db,
            assignment.parent_assignment_id,
            "handoff_confirmed",
            actor=assignment.person_id,
        )
    db.commit()
    return True, "已确认"


def _next_rotation_person(
    db: Session, slot: Slot, exclude_ids: set[int], after_person_id: int | None = None
) -> tuple[Person | None, int | None]:
    rotation = db.get(Rotation, slot.rotation_id)
    if rotation is None:
        return None, None
    members = db.scalars(
        select(RotationMember)
        .where(RotationMember.rotation_id == rotation.id)
        .order_by(RotationMember.sort_order, RotationMember.id)
    ).all()
    if not members:
        return None, None
    count = len(members)
    start = rotation.cursor
    if after_person_id is not None:
        for index, member in enumerate(members):
            if member.person_id == after_person_id:
                start = (index + 1) % count
                break
    for offset in range(count):
        index = (start + offset) % count
        member = members[index]
        if not member.active or member.person_id in exclude_ids:
            continue
        person = db.get(Person, member.person_id)
        if person is None or not person.active:
            continue
        if slot.duty_type == "clean" and person.office_id != slot.office_id:
            continue
        if not is_available(db, person.id, slot.day):
            continue
        if has_conflict(db, person.id, slot.day):
            continue
        return person, index
    return None, None


def _start_handoff(
    db: Session, original: Assignment, target: Person, source: str
) -> Assignment:
    slot = db.get(Slot, original.slot_id)
    original.status = "transferred"
    slot.current_assignment_id = None
    assignment = create_assignment(
        db, slot, target, source, requires_explicit=True, parent=original
    )
    event(
        db,
        original.id,
        f"handoff_{source}",
        detail=f"to={target.name}({target.id})",
        actor=original.person_id,
    )
    return assignment


def decline(db: Session, token: str) -> tuple[bool, str, str | None]:
    """顺延给下一位。返回 (成功, 提示, 新 token)。"""
    assignment = get_by_token(db, token)
    if assignment is None:
        return False, "链接无效", None
    if assignment.status != "pending":
        return False, "该班次已处理", None
    slot = db.get(Slot, assignment.slot_id)
    person = db.get(Person, assignment.person_id)
    if person is not None and person.decline_streak >= 2:
        return False, "你已连续顺延 2 次，请本人值班或联系管理员调整", None
    target, index = _next_rotation_person(
        db, slot, {assignment.person_id}, after_person_id=assignment.person_id
    )
    if target is None:
        return False, "当前池子里没有可顺延的人，请联系管理员", None
    new_assignment = _start_handoff(db, assignment, target, "reassign")
    if person is not None:
        person.decline_streak += 1
        # 让出的班次记一次欠班，之后出现空位时优先补给他
        grant_debt_credit(
            db,
            person.id,
            slot.duty_type,
            slot.office_id,
            reason="顺延补班优先",
        )
    rotation = db.get(Rotation, slot.rotation_id)
    rotation.cursor = (index + 1) % max(
        len(
            db.scalars(
                select(RotationMember).where(RotationMember.rotation_id == rotation.id)
            ).all()
        ),
        1,
    )
    db.commit()
    return True, f"已顺延给 {target.name}，等待对方确认", new_assignment.token


def designate(db: Session, token: str, target_id: int) -> tuple[bool, str, str | None]:
    assignment = get_by_token(db, token)
    if assignment is None:
        return False, "链接无效", None
    if assignment.status != "pending":
        return False, "该班次已处理", None
    slot = db.get(Slot, assignment.slot_id)
    allowed = {p.id for p in eligible_people(db, slot, assignment.person_id)}
    if target_id not in allowed:
        return False, "该人员不可用或不在本池范围内", None
    target = db.get(Person, target_id)
    new_assignment = _start_handoff(db, assignment, target, "delegate")
    event(
        db,
        new_assignment.id,
        "delegated",
        detail=f"from={assignment.person_id}",
    )
    db.commit()
    return True, f"已指定 {target.name}，等待对方确认", new_assignment.token


def swap(db: Session, token: str, target_id: int) -> tuple[bool, str, str | None]:
    assignment = get_by_token(db, token)
    if assignment is None:
        return False, "链接无效", None
    if assignment.status != "pending":
        return False, "该班次已处理", None
    slot = db.get(Slot, assignment.slot_id)
    allowed = {p.id for p in eligible_people(db, slot, assignment.person_id)}
    if target_id not in allowed:
        return False, "该人员不可用或不在本池范围内", None
    target = db.get(Person, target_id)
    new_assignment = _start_handoff(db, assignment, target, "swap")
    db.add(
        SwapIOU(
            department_id=slot.department_id,
            duty_type=slot.duty_type,
            office_id=slot.office_id,
            from_person_id=assignment.person_id,
            to_person_id=target.id,
            remaining=1,
            status="pending",
            assignment_id=new_assignment.id,
            expires_at=now() + timedelta(days=180),
        )
    )
    event(
        db,
        new_assignment.id,
        "swap_requested",
        detail=f"from={assignment.person_id}",
    )
    db.commit()
    return True, f"已发起与 {target.name} 的交换，等待对方确认", new_assignment.token


def _revert_handoff(db: Session, assignment: Assignment) -> str | None:
    parent = db.get(Assignment, assignment.parent_assignment_id)
    if parent is None:
        assignment.status = "cancelled"
        return None
    slot = db.get(Slot, assignment.slot_id)
    assignment.status = "cancelled"
    event(db, assignment.id, "handoff_reverted", actor=assignment.person_id)
    iou = db.scalar(
        select(SwapIOU).where(
            SwapIOU.assignment_id == assignment.id, SwapIOU.status == "pending"
        )
    )
    if iou:
        iou.status = "cancelled"
    parent.status = "pending"
    if parent.deadline < now():
        parent.status = "auto_accepted"
        event(db, parent.id, "auto_accepted", detail="转办超时退回后已过截止时间")
    slot.current_assignment_id = parent.id
    slot.status = "filled"
    event(db, parent.id, "restored", detail="对方未接受，班次退回")
    if parent.status == "pending":
        person = db.get(Person, parent.person_id)
        if person is not None:
            schedule_notices(
                db,
                parent,
                slot,
                person,
                immediate=True,
                stage="returned",
                dedup_suffix=str(assignment.id),
            )
    return parent.token


def reject_handoff(db: Session, token: str) -> tuple[bool, str, str | None]:
    assignment = get_by_token(db, token)
    if assignment is None:
        return False, "链接无效", None
    if not assignment.requires_explicit or not assignment.parent_assignment_id:
        return False, "该班次不是转办班次", None
    if assignment.status != "pending":
        return False, "该班次已处理", None
    parent_token = _revert_handoff(db, assignment)
    db.commit()
    return True, "已退回原值班人", parent_token


def auto_accept_due(db: Session) -> int:
    due = db.scalars(
        select(Assignment).where(
            Assignment.status == "pending",
            Assignment.requires_explicit.is_(False),
            Assignment.deadline < now(),
        )
    ).all()
    count = 0
    for assignment in due:
        assignment.status = "auto_accepted"
        person = db.get(Person, assignment.person_id)
        if person is not None:
            person.decline_streak = 0
        event(db, assignment.id, "auto_accepted", detail="超时未操作，默认接受")
        count += 1
    if count:
        db.commit()
    return count


def revert_expired_handoffs(db: Session) -> int:
    due = db.scalars(
        select(Assignment).where(
            Assignment.status == "pending",
            Assignment.requires_explicit.is_(True),
            Assignment.deadline < now(),
        )
    ).all()
    count = 0
    for assignment in due:
        _revert_handoff(db, assignment)
        count += 1
    if count:
        db.commit()
    return count
