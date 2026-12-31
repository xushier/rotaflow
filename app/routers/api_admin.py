from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from ..config import now, settings
from ..db import get_db
from ..models import (
    Assignment,
    AssignmentEvent,
    CalendarDay,
    Department,
    HolidayDutyDay,
    Notice,
    NotifyPolicy,
    NotifyTemplate,
    Office,
    Person,
    PersonUnavailable,
    PriorityCredit,
    Rotation,
    RotationMember,
    ScheduleRule,
    Slot,
    SwapIOU,
    User,
)
from ..security import (
    require_admin_user,
    require_editor,
    require_user,
    session_user,
    sign_in,
    verify_password,
)
from ..services.calendar import CalendarResolver, TYPE_LABELS, weekday_cn
from ..services.planning import (
    delete_slots,
    eligible_people,
    ensure_policies,
    ensure_rotations,
    generate_slots,
    reassign_slot,
    replan_future,
    reset_department_schedule,
)

router = APIRouter(prefix="/api/admin", tags=["admin-api"])

DUTY_LABEL = {"duty": "值班", "clean": "值日"}
STATUS_LABEL = {
    "pending": "待确认",
    "confirmed": "已确认",
    "auto_accepted": "已默认接受",
    "transferred": "已转出",
    "cancelled": "已取消",
}
SOURCE_LABEL = {
    "rotation": "正常轮值",
    "priority": "返岗优先补班",
    "iou": "换班履约",
    "reassign": "顺延",
    "delegate": "指定他人",
    "swap": "换班",
    "admin": "管理员调整",
}
SLOT_STATUS_LABEL = {
    "open": "待分配",
    "filled": "已分配",
    "unfilled": "待补",
    "cancelled": "已取消",
    "cancelled_calendar": "日历变更取消",
    "deleted": "已删除",
}


class LoginIn(BaseModel):
    username: str = "admin"
    password: str


class AssignIn(BaseModel):
    person_id: int


class GenerateIn(BaseModel):
    start: date | None = None
    end: date | None = None


class ResetIn(BaseModel):
    include_unavailable: bool = True
    regenerate: bool = True


@router.get("/session")
def session_state(request: Request):
    user = session_user(request)
    return {
        "authenticated": user is not None,
        "user": user,
        "base_url": settings.base_url,
    }


@router.post("/login")
def login(payload: LoginIn, request: Request, db: Session = Depends(get_db)):
    username = payload.username.strip()
    user = db.scalar(select(User).where(User.username == username))
    if user is None or not user.active or not verify_password(
        payload.password, user.password_hash
    ):
        raise HTTPException(status_code=401, detail="用户名或密码不正确")
    user.last_login_at = now()
    db.commit()
    sign_in(request, user)
    return {"ok": True}


@router.post("/logout")
def logout(request: Request):
    request.session.clear()
    return {"ok": True}


class DepartmentIn(BaseModel):
    name: str = ""


@router.get("/departments", dependencies=[Depends(require_user)])
def list_departments(db: Session = Depends(get_db)):
    today = now().date()
    rows = []
    for dept in db.scalars(select(Department).order_by(Department.id)).all():
        people = db.scalar(
            select(func.count())
            .select_from(Person)
            .where(Person.department_id == dept.id, Person.active.is_(True))
        )
        offices = db.scalar(
            select(func.count())
            .select_from(Office)
            .where(Office.department_id == dept.id, Office.active.is_(True))
        )
        people_total = db.scalar(
            select(func.count())
            .select_from(Person)
            .where(Person.department_id == dept.id)
        )
        office_total = db.scalar(
            select(func.count())
            .select_from(Office)
            .where(Office.department_id == dept.id)
        )
        upcoming = db.scalar(
            select(func.count())
            .select_from(Slot)
            .where(Slot.department_id == dept.id, Slot.day >= today)
        )
        unfilled = db.scalar(
            select(func.count())
            .select_from(Slot)
            .where(
                Slot.department_id == dept.id,
                Slot.day >= today,
                Slot.status == "unfilled",
            )
        )
        rows.append(
            {
                "id": dept.id,
                "name": dept.name,
                "people_count": people or 0,
                "office_count": offices or 0,
                "people_total": people_total or 0,
                "office_total": office_total or 0,
                "upcoming": upcoming or 0,
                "unfilled": unfilled or 0,
            }
        )
    return {"items": rows}


@router.post("/departments", dependencies=[Depends(require_admin_user)])
def create_department(payload: DepartmentIn, db: Session = Depends(get_db)):
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="部门名称不能为空")
    if db.scalar(select(Department).where(Department.name == name)):
        raise HTTPException(status_code=400, detail="部门已存在")

    dept = Department(name=name)
    db.add(dept)
    db.flush()
    ensure_policies(db, dept.id)
    ensure_rotations(db, dept.id)
    db.commit()
    return {"ok": True, "id": dept.id, "name": dept.name}


def _purge_department(db: Session, dept_id: int) -> dict[str, int]:
    """彻底删除部门及其全部数据：人员、办公室、班次、分配、通知、台账、换班与欠班。"""
    slot_ids = select(Slot.id).where(Slot.department_id == dept_id)
    assignment_ids = select(Assignment.id).where(Assignment.slot_id.in_(slot_ids))
    people_ids = select(Person.id).where(Person.department_id == dept_id)
    office_ids = select(Office.id).where(Office.department_id == dept_id)
    rotation_ids = select(Rotation.id).where(Rotation.department_id == dept_id)

    stats = {
        "people": db.scalar(
            select(func.count()).select_from(Person).where(Person.department_id == dept_id)
        )
        or 0,
        "offices": db.scalar(
            select(func.count()).select_from(Office).where(Office.department_id == dept_id)
        )
        or 0,
        "slots": db.scalar(
            select(func.count()).select_from(Slot).where(Slot.department_id == dept_id)
        )
        or 0,
        "assignments": db.scalar(
            select(func.count())
            .select_from(Assignment)
            .where(Assignment.slot_id.in_(slot_ids))
        )
        or 0,
        "notices": db.scalar(
            select(func.count())
            .select_from(Notice)
            .where(Notice.assignment_id.in_(assignment_ids))
        )
        or 0,
    }

    # 先删引用方，再删被引用行，避免外键约束报错
    db.execute(delete(SwapIOU).where(SwapIOU.department_id == dept_id))
    db.execute(delete(Notice).where(Notice.assignment_id.in_(assignment_ids)))
    db.execute(
        delete(AssignmentEvent).where(AssignmentEvent.assignment_id.in_(assignment_ids))
    )
    db.execute(
        update(Assignment)
        .where(Assignment.parent_assignment_id.in_(assignment_ids))
        .values(parent_assignment_id=None)
    )
    db.execute(delete(Assignment).where(Assignment.slot_id.in_(slot_ids)))
    db.execute(
        update(Slot)
        .where(Slot.department_id == dept_id)
        .values(current_assignment_id=None)
    )
    db.execute(delete(Slot).where(Slot.department_id == dept_id))
    db.execute(delete(RotationMember).where(RotationMember.rotation_id.in_(rotation_ids)))
    db.execute(delete(Rotation).where(Rotation.department_id == dept_id))
    db.execute(
        delete(PersonUnavailable).where(PersonUnavailable.person_id.in_(people_ids))
    )
    db.execute(
        delete(PriorityCredit).where(
            or_(
                PriorityCredit.person_id.in_(people_ids),
                PriorityCredit.office_id.in_(office_ids),
            )
        )
    )
    db.execute(delete(Person).where(Person.department_id == dept_id))
    db.execute(delete(NotifyPolicy).where(NotifyPolicy.department_id == dept_id))
    db.execute(delete(NotifyTemplate).where(NotifyTemplate.department_id == dept_id))
    db.execute(delete(CalendarDay).where(CalendarDay.department_id == dept_id))
    db.execute(delete(HolidayDutyDay).where(HolidayDutyDay.department_id == dept_id))
    db.execute(delete(ScheduleRule).where(ScheduleRule.department_id == dept_id))
    db.execute(delete(Office).where(Office.department_id == dept_id))
    db.flush()
    return stats


@router.delete("/departments/{dept_id}", dependencies=[Depends(require_admin_user)])
def delete_department(dept_id: int, purge: bool = False, db: Session = Depends(get_db)):
    dept = db.get(Department, dept_id)
    if dept is None:
        raise HTTPException(status_code=404, detail="部门不存在")

    if purge:
        stats = _purge_department(db, dept_id)
        db.delete(dept)
        db.commit()
        return {"ok": True, "purged": stats}

    def count(model) -> int:
        return db.scalar(
            select(func.count())
            .select_from(model)
            .where(model.department_id == dept_id)
        ) or 0

    people_count = count(Person)
    if people_count:
        raise HTTPException(
            status_code=400,
            detail=(
                f"该部门下还有 {people_count} 名人员（含已停用），"
                "请先删除人员，或改用彻底删除"
            ),
        )
    office_count = count(Office)
    if office_count:
        raise HTTPException(
            status_code=400,
            detail=f"该部门下还有 {office_count} 个办公室，请先删除办公室，或改用彻底删除",
        )
    assigned = db.scalar(
        select(func.count())
        .select_from(Assignment)
        .join(Slot, Slot.id == Assignment.slot_id)
        .where(Slot.department_id == dept_id)
    )
    if assigned:
        raise HTTPException(
            status_code=400, detail="该部门已有排班记录，不能删除；请改用彻底删除"
        )

    # 空部门可能有系统自动生成但尚未分配的班次，一并清理
    db.execute(delete(Slot).where(Slot.department_id == dept_id))
    rotation_ids = db.scalars(
        select(Rotation.id).where(Rotation.department_id == dept_id)
    ).all()
    if rotation_ids:
        db.execute(
            delete(RotationMember).where(RotationMember.rotation_id.in_(rotation_ids))
        )
    db.execute(delete(Rotation).where(Rotation.department_id == dept_id))
    db.execute(delete(NotifyPolicy).where(NotifyPolicy.department_id == dept_id))
    db.execute(delete(NotifyTemplate).where(NotifyTemplate.department_id == dept_id))
    db.execute(delete(CalendarDay).where(CalendarDay.department_id == dept_id))
    db.execute(delete(HolidayDutyDay).where(HolidayDutyDay.department_id == dept_id))
    db.execute(delete(ScheduleRule).where(ScheduleRule.department_id == dept_id))
    db.execute(delete(SwapIOU).where(SwapIOU.department_id == dept_id))
    db.delete(dept)
    db.commit()
    return {"ok": True}


@router.get("/departments/{dept_id}/schedule", dependencies=[Depends(require_user)])
def schedule(
    dept_id: int,
    start: str = "",
    end: str = "",
    duty_type: str = "",
    office_id: int | None = None,
    status: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=5, le=500),
    db: Session = Depends(get_db),
):
    dept = db.get(Department, dept_id)
    if dept is None:
        raise HTTPException(status_code=404, detail="部门不存在")

    today = now().date()
    try:
        range_start = date.fromisoformat(start) if start else today
        range_end = date.fromisoformat(end) if end else today + timedelta(days=13)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="日期格式应为 YYYY-MM-DD") from exc
    if range_end < range_start:
        raise HTTPException(status_code=400, detail="结束日期不能早于开始日期")

    conditions = [
        Slot.department_id == dept_id,
        Slot.day >= range_start,
        Slot.day <= range_end,
    ]
    if duty_type in ("duty", "clean"):
        conditions.append(Slot.duty_type == duty_type)
    if office_id:
        conditions.append(Slot.office_id == office_id)
    if status:
        conditions.append(Slot.status == status)
    else:
        conditions.append(Slot.status != "deleted")

    total = db.scalar(select(func.count()).select_from(Slot).where(*conditions)) or 0
    slots = db.scalars(
        select(Slot)
        .where(*conditions)
        .order_by(Slot.day, Slot.duty_type, Slot.office_id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    assignment_ids = [s.current_assignment_id for s in slots if s.current_assignment_id]
    assignments = (
        {
            a.id: a
            for a in db.scalars(
                select(Assignment).where(Assignment.id.in_(assignment_ids))
            ).all()
        }
        if assignment_ids
        else {}
    )
    person_ids = {a.person_id for a in assignments.values()}
    people = (
        {p.id: p for p in db.scalars(select(Person).where(Person.id.in_(person_ids))).all()}
        if person_ids
        else {}
    )
    offices = {
        o.id: o
        for o in db.scalars(select(Office).where(Office.department_id == dept_id)).all()
    }
    resolver = CalendarResolver(db, dept_id, range_start, range_end)

    items = []
    for slot in slots:
        assignment = assignments.get(slot.current_assignment_id)
        person = people.get(assignment.person_id) if assignment else None
        office = offices.get(slot.office_id) if slot.office_id else None
        day_type = resolver.day_type(slot.day)
        items.append(
            {
                "slot_id": slot.id,
                "day": slot.day.isoformat(),
                "weekday": weekday_cn(slot.day),
                "day_type": day_type,
                "day_type_label": TYPE_LABELS.get(day_type, day_type),
                "duty_type": slot.duty_type,
                "duty_type_label": DUTY_LABEL.get(slot.duty_type, slot.duty_type),
                "office_id": slot.office_id,
                "office_name": office.name if office else "",
                "slot_status": slot.status,
                "slot_status_label": SLOT_STATUS_LABEL.get(slot.status, slot.status),
                "assignment": (
                    {
                        "id": assignment.id,
                        "person_id": assignment.person_id,
                        "person_name": person.name if person else "",
                        "status": assignment.status,
                        "status_label": STATUS_LABEL.get(
                            assignment.status, assignment.status
                        ),
                        "source": assignment.source,
                        "source_label": SOURCE_LABEL.get(
                            assignment.source, assignment.source
                        ),
                        "deadline": assignment.deadline.strftime("%Y-%m-%d %H:%M"),
                        "link_opened": bool(assignment.link_opened_at),
                    }
                    if assignment
                    else None
                ),
            }
        )

    upcoming = db.scalar(
        select(func.count())
        .select_from(Slot)
        .where(
            Slot.department_id == dept_id,
            Slot.day >= today,
            Slot.status != "deleted",
        )
    ) or 0
    pending = db.scalar(
        select(func.count())
        .select_from(Assignment)
        .join(Slot, Slot.id == Assignment.slot_id)
        .where(
            Slot.department_id == dept_id,
            Slot.day >= today,
            Slot.status != "deleted",
            Assignment.status == "pending",
        )
    ) or 0
    unfilled = db.scalar(
        select(func.count())
        .select_from(Slot)
        .where(
            Slot.department_id == dept_id,
            Slot.day >= today,
            Slot.status == "unfilled",
        )
    ) or 0
    iou = db.scalar(
        select(func.count())
        .select_from(SwapIOU)
        .where(
            SwapIOU.department_id == dept_id,
            SwapIOU.status.in_(("pending", "open")),
        )
    ) or 0

    return {
        "department": {"id": dept.id, "name": dept.name},
        "range": {"start": range_start.isoformat(), "end": range_end.isoformat()},
        "offices": [{"id": o.id, "name": o.name} for o in offices.values() if o.active],
        "summary": {
            "upcoming": upcoming,
            "pending": pending,
            "unfilled": unfilled,
            "iou": iou,
        },
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/departments/{dept_id}/stats", dependencies=[Depends(require_user)])
def department_stats(dept_id: int, db: Session = Depends(get_db)):
    """按人员与年度统计值班 / 值日次数（仅有效分配，含未来已排班）。"""
    dept = db.get(Department, dept_id)
    if dept is None:
        raise HTTPException(status_code=404, detail="部门不存在")
    today = now().date()

    people_rows = db.execute(
        select(Person.id, Person.name, Person.active, Office.name)
        .outerjoin(Office, Office.id == Person.office_id)
        .where(Person.department_id == dept_id)
        .order_by(Person.sort_order, Person.id)
    ).all()
    people = {
        row[0]: {
            "person_id": row[0],
            "name": row[1],
            "active": bool(row[2]),
            "office_name": row[3] or "",
            "duty": 0,
            "clean": 0,
            "total": 0,
            "years": {},
            "last_day": "",
        }
        for row in people_rows
    }

    rows = db.execute(
        select(Assignment.person_id, Slot.day, Slot.duty_type)
        .join(Slot, Slot.id == Assignment.slot_id)
        .where(
            Slot.department_id == dept_id,
            Assignment.status.in_(("pending", "confirmed", "auto_accepted")),
        )
    ).all()

    summary = {
        "duty": 0,
        "clean": 0,
        "total": 0,
        "past_duty": 0,
        "past_clean": 0,
        "past_total": 0,
        "people": 0,
    }
    by_year: dict[int, dict] = {}

    for person_id, day, duty_type in rows:
        year = day.year
        bucket = by_year.setdefault(
            year,
            {
                "year": year,
                "duty": 0,
                "clean": 0,
                "total": 0,
                "past_duty": 0,
                "past_clean": 0,
                "past_total": 0,
            },
        )
        bucket[duty_type] += 1
        bucket["total"] += 1
        summary[duty_type] += 1
        summary["total"] += 1
        if day < today:
            bucket[f"past_{duty_type}"] += 1
            bucket["past_total"] += 1
            summary[f"past_{duty_type}"] += 1
            summary["past_total"] += 1

        item = people.get(person_id)
        if item is None:
            continue
        item[duty_type] += 1
        item["total"] += 1
        day_text = day.isoformat()
        if day_text > item["last_day"]:
            item["last_day"] = day_text
        year_item = item["years"].setdefault(
            year, {"duty": 0, "clean": 0, "total": 0}
        )
        year_item[duty_type] += 1
        year_item["total"] += 1

    items = sorted(people.values(), key=lambda p: (-p["total"], p["name"]))
    summary["people"] = sum(1 for p in items if p["total"] > 0)

    return {
        "department": {"id": dept.id, "name": dept.name},
        "today": today.isoformat(),
        "summary": summary,
        "years": sorted(by_year),
        "by_year": [by_year[y] for y in sorted(by_year)],
        "items": items,
    }


@router.post(
    "/departments/{dept_id}/generate", dependencies=[Depends(require_editor)]
)
def generate(dept_id: int, payload: GenerateIn, db: Session = Depends(get_db)):
    dept = db.get(Department, dept_id)
    if dept is None:
        raise HTTPException(status_code=404, detail="部门不存在")
    today = now().date()
    start = payload.start or today
    end = payload.end or (start + timedelta(days=13))
    if end < start:
        raise HTTPException(status_code=400, detail="结束日期不能早于开始日期")
    try:
        stats = generate_slots(db, dept_id, start, end)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        raise HTTPException(status_code=400, detail=f"生成失败：{exc}") from exc
    return {
        "ok": True,
        "created": stats["created"],
        "restored": stats["restored"],
        "assigned": stats["assigned"],
        "unfilled": stats["unfilled"],
        "cancelled": stats["cancelled"],
    }


@router.get("/slots/{slot_id}/candidates", dependencies=[Depends(require_user)])
def slot_candidates(slot_id: int, db: Session = Depends(get_db)):
    slot = db.get(Slot, slot_id)
    if slot is None:
        raise HTTPException(status_code=404, detail="班次不存在")
    people = eligible_people(db, slot, exclude_assignment_id=slot.current_assignment_id)
    offices = {
        o.id: o
        for o in db.scalars(
            select(Office).where(Office.department_id == slot.department_id)
        ).all()
    }
    return {
        "items": [
            {
                "id": p.id,
                "name": p.name,
                "office_id": p.office_id,
                "office_name": offices[p.office_id].name if p.office_id in offices else "",
            }
            for p in people
        ]
    }


@router.post("/slots/{slot_id}/assign", dependencies=[Depends(require_editor)])
def assign(slot_id: int, payload: AssignIn, db: Session = Depends(get_db)):
    slot = db.get(Slot, slot_id)
    if slot is None:
        raise HTTPException(status_code=404, detail="班次不存在")
    _, error = reassign_slot(db, slot, payload.person_id)
    if error:
        raise HTTPException(status_code=400, detail=error)
    return {"ok": True}


@router.post("/slots/{slot_id}/cancel", dependencies=[Depends(require_editor)])
def cancel(slot_id: int, db: Session = Depends(get_db)):
    slot = db.get(Slot, slot_id)
    if slot is None:
        raise HTTPException(status_code=404, detail="班次不存在")
    if slot.current_assignment_id:
        assignment = db.get(Assignment, slot.current_assignment_id)
        if assignment:
            assignment.status = "cancelled"
            db.add(
                AssignmentEvent(
                    assignment_id=assignment.id, event_type="cancelled_by_admin"
                )
            )
    slot.current_assignment_id = None
    slot.status = "cancelled"
    db.commit()
    return {"ok": True}


class SlotIdsIn(BaseModel):
    slot_ids: list[int] = []


@router.post(
    "/departments/{dept_id}/slots/delete", dependencies=[Depends(require_editor)]
)
def remove_slots(dept_id: int, payload: SlotIdsIn, db: Session = Depends(get_db)):
    dept = db.get(Department, dept_id)
    if dept is None:
        raise HTTPException(status_code=404, detail="部门不存在")
    if not payload.slot_ids:
        raise HTTPException(status_code=400, detail="请选择要删除的班次")
    removed = delete_slots(db, dept_id, payload.slot_ids)
    db.commit()
    return {"ok": True, "removed": removed}


@router.post(
    "/departments/{dept_id}/reset", dependencies=[Depends(require_editor)]
)
def reset(dept_id: int, payload: ResetIn, db: Session = Depends(get_db)):
    """重置部门排班：清空全部班次与派生数据，轮转光标归零。"""
    dept = db.get(Department, dept_id)
    if dept is None:
        raise HTTPException(status_code=404, detail="部门不存在")
    try:
        stats = reset_department_schedule(
            db, dept_id, include_unavailable=payload.include_unavailable
        )
        generated = None
        if payload.regenerate:
            today = now().date()
            generated = generate_slots(
                db, dept_id, today, today + timedelta(days=settings.plan_horizon_days)
            )
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        raise HTTPException(status_code=400, detail=f"重置失败：{exc}") from exc
    db.commit()
    return {"ok": True, **stats, "generated": generated}


@router.post(
    "/departments/{dept_id}/replan", dependencies=[Depends(require_editor)]
)
def replan(dept_id: int, payload: GenerateIn, db: Session = Depends(get_db)):
    """按人员当前顺序重排未来班次（仅撤销未确认的轮值分配）。"""
    dept = db.get(Department, dept_id)
    if dept is None:
        raise HTTPException(status_code=404, detail="部门不存在")
    today = now().date()
    start = payload.start or today
    end = payload.end or (start + timedelta(days=settings.plan_horizon_days))
    if end < start:
        raise HTTPException(status_code=400, detail="结束日期不能早于开始日期")
    stats = replan_future(db, dept_id, start, end)
    return {"ok": True, **stats}
