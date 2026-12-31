from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import now
from ..db import get_db
from ..models import Assignment, Department, Office, Person, Slot
from ..services import actions
from ..services.calendar import weekday_cn
from ..services.planning import eligible_people, mark_unavailable

router = APIRouter(prefix="/api/h5", tags=["h5-api"])

STATUS_LABELS = {
    "pending": "待确认",
    "confirmed": "已确认",
    "auto_accepted": "已默认接受",
    "transferred": "已转出",
    "cancelled": "已取消",
}
SOURCE_LABELS = {
    "rotation": "正常轮值",
    "priority": "返岗优先补班",
    "iou": "换班履约",
    "reassign": "顺延",
    "delegate": "指定他人",
    "swap": "换班",
    "admin": "管理员调整",
}
DUTY_LABELS = {"duty": "值班", "clean": "值日"}


class PersonAction(BaseModel):
    person_id: int


class UnavailableIn(BaseModel):
    days: int = 1
    kind: str = "trip"


def _get_or_404(db: Session, token: str) -> Assignment:
    assignment = actions.get_by_token(db, token)
    if assignment is None:
        raise HTTPException(status_code=404, detail="链接无效或已失效")
    return assignment


@router.get("/assignments/{token}")
def get_assignment(token: str, db: Session = Depends(get_db)):
    assignment = _get_or_404(db, token)
    actions.open_link(db, assignment)

    slot = db.get(Slot, assignment.slot_id)
    person = db.get(Person, assignment.person_id)
    if slot is None or person is None:
        raise HTTPException(status_code=404, detail="班次数据不完整")

    department = db.get(Department, slot.department_id)
    office = db.get(Office, slot.office_id) if slot.office_id else None

    parent_person = None
    if assignment.parent_assignment_id:
        parent = db.get(Assignment, assignment.parent_assignment_id)
        if parent is not None:
            parent_person = db.get(Person, parent.person_id)

    child = db.scalar(
        select(Assignment)
        .where(
            Assignment.parent_assignment_id == assignment.id,
            Assignment.status != "cancelled",
        )
        .order_by(Assignment.id.desc())
    )
    child_person = db.get(Person, child.person_id) if child else None

    eligible = []
    if assignment.status == "pending" and not assignment.requires_explicit:
        eligible = eligible_people(db, slot, assignment.person_id)
    office_names = {
        item.office_id: db.get(Office, item.office_id).name
        for item in eligible
        if item.office_id
    }

    return {
        "assignment": {
            "token": assignment.token,
            "status": assignment.status,
            "status_label": STATUS_LABELS.get(assignment.status, assignment.status),
            "requires_explicit": assignment.requires_explicit,
            "deadline_label": assignment.deadline.strftime("%m月%d日 %H:%M"),
            "source": assignment.source,
            "source_label": SOURCE_LABELS.get(assignment.source, assignment.source),
            "confirmed_at": (
                assignment.confirmed_at.strftime("%m月%d日 %H:%M")
                if assignment.confirmed_at
                else ""
            ),
        },
        "slot": {
            "day": slot.day.isoformat(),
            "day_label": slot.day.strftime("%m月%d日"),
            "weekday": weekday_cn(slot.day),
            "duty_type": slot.duty_type,
            "duty_type_label": DUTY_LABELS.get(slot.duty_type, slot.duty_type),
            "department_name": department.name if department else "",
            "office_name": office.name if office else "",
        },
        "person": {"id": person.id, "name": person.name},
        "parent_person": (
            {"name": parent_person.name} if parent_person is not None else None
        ),
        "child": (
            {
                "person_name": child_person.name if child_person else "",
                "status_label": STATUS_LABELS.get(child.status, child.status),
            }
            if child is not None
            else None
        ),
        "eligible": [
            {
                "id": item.id,
                "name": item.name,
                "office_name": office_names.get(item.office_id, ""),
            }
            for item in eligible
        ],
        "is_handoff": bool(
            assignment.requires_explicit and assignment.parent_assignment_id
        ),
        "can_adjust": assignment.status == "pending"
        and not assignment.requires_explicit,
        "can_report_unavailable": assignment.status
        in ("pending", "confirmed", "auto_accepted")
        and slot.day >= now().date(),
    }


@router.post("/assignments/{token}/confirm")
def confirm(token: str, db: Session = Depends(get_db)):
    ok, msg = actions.confirm(db, token)
    return {"ok": ok, "message": msg}


@router.post("/assignments/{token}/decline")
def decline(token: str, db: Session = Depends(get_db)):
    ok, msg, next_token = actions.decline(db, token)
    return {"ok": ok, "message": msg, "next_token": next_token}


@router.post("/assignments/{token}/designate")
def designate(token: str, payload: PersonAction, db: Session = Depends(get_db)):
    ok, msg, next_token = actions.designate(db, token, payload.person_id)
    return {"ok": ok, "message": msg, "next_token": next_token}


@router.post("/assignments/{token}/swap")
def swap(token: str, payload: PersonAction, db: Session = Depends(get_db)):
    ok, msg, next_token = actions.swap(db, token, payload.person_id)
    return {"ok": ok, "message": msg, "next_token": next_token}


@router.post("/assignments/{token}/reject")
def reject(token: str, db: Session = Depends(get_db)):
    ok, msg, parent_token = actions.reject_handoff(db, token)
    return {"ok": ok, "message": msg, "parent_token": parent_token}


@router.post("/assignments/{token}/unavailable")
def report_unavailable(
    token: str, payload: UnavailableIn, db: Session = Depends(get_db)
):
    """本人自助登记出差/请假：立即生效，受影响班次自动顺延。"""
    assignment = _get_or_404(db, token)
    if assignment.status not in ("pending", "confirmed", "auto_accepted"):
        raise HTTPException(status_code=400, detail="该班次已处理，无法登记")
    if payload.kind not in ("trip", "leave"):
        raise HTTPException(status_code=400, detail="请选择出差或请假")
    if payload.days < 1 or payload.days > 60:
        raise HTTPException(status_code=400, detail="天数应在 1-60 天之间")
    slot = db.get(Slot, assignment.slot_id)
    if slot is None:
        raise HTTPException(status_code=404, detail="班次数据不完整")
    if slot.day < now().date():
        raise HTTPException(status_code=400, detail="该班次已过期，请联系管理员")

    start = max(slot.day, now().date())
    end = start + timedelta(days=payload.days - 1)
    stats = mark_unavailable(
        db,
        slot.department_id,
        [assignment.person_id],
        start,
        end,
        payload.kind,
        note="H5 自助登记",
        reassign=True,
    )
    label = "出差" if payload.kind == "trip" else "请假"
    parts = [f"已登记{label} {start.strftime('%m月%d日')} 起 {payload.days} 天"]
    if stats["reassigned"]:
        parts.append(f"{stats['reassigned']} 个班次已顺延")
    if stats["unfilled"]:
        parts.append(f"{stats['unfilled']} 个班次暂未排到人")
    parts.append("返岗后优先补班")
    return {"ok": True, "message": "，".join(parts), "stats": stats}
