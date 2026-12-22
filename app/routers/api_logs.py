from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import now
from ..db import get_db
from ..models import Assignment, AssignmentEvent, Department, Notice, Office, Person, Slot
from ..services.calendar import weekday_cn
from ..security import require_user

router = APIRouter(
    prefix="/api/admin",
    tags=["admin-api"],
    dependencies=[Depends(require_user)],
)

DUTY_LABELS = {"duty": "值班", "clean": "值日"}
SOURCE_LABELS = {
    "rotation": "正常轮值",
    "priority": "返岗优先补班",
    "iou": "换班履约",
    "reassign": "顺延",
    "delegate": "指定他人",
    "swap": "换班",
    "admin": "管理员调整",
}
KIND_LABELS = {"trip": "出差", "leave": "请假", "other": "其他"}

EVENT_LABELS = {
    "created": "生成班次",
    "confirmed": "人员确认",
    "auto_accepted": "超时默认接受",
    "link_opened": "打开确认链接",
    "cancelled_by_admin": "管理员取消班次",
    "cancelled_by_calendar": "日历变更取消",
    "cancelled_unavailable": "出差请假重排",
    "admin_reassigned": "管理员调整人员",
    "handoff_reassign": "顺延给下一位",
    "handoff_delegate": "指定他人",
    "handoff_swap": "发起换班",
    "handoff_confirmed": "转办已确认",
    "handoff_reverted": "对方未接受退回",
    "restored": "班次退回原值班人",
    "delegated": "已指定他人",
    "swap_requested": "已发起换班",
    "iou_activated": "换班正式生效",
    "iou_transferred": "换班履约转出",
}

CHANNEL_LABELS = {"wecom": "企业微信", "sms": "短信"}
STAGE_LABELS = {"d1": "前一天", "d0": "当天", "now": "立即"}
NOTICE_STATUS_LABELS = {
    "pending": "待发送",
    "sent": "已发送",
    "failed": "发送失败",
    "skipped": "已跳过",
}


def _department(db: Session, dept_id: int) -> Department:
    dept = db.get(Department, dept_id)
    if dept is None:
        raise HTTPException(status_code=404, detail="部门不存在")
    return dept


def _parse_range(start: str, end: str) -> tuple[date, date]:
    today = now().date()
    try:
        range_start = date.fromisoformat(start) if start else today - timedelta(days=14)
        range_end = date.fromisoformat(end) if end else today + timedelta(days=14)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="日期格式应为 YYYY-MM-DD") from exc
    if range_end < range_start:
        raise HTTPException(status_code=400, detail="结束日期不能早于开始日期")
    if (range_end - range_start).days > 366:
        raise HTTPException(status_code=400, detail="单次查询范围不能超过一年")
    return range_start, range_end


def _detail_text(raw: str) -> str:
    if not raw:
        return ""
    parts = []
    for chunk in raw.split():
        if "=" not in chunk:
            parts.append(chunk)
            continue
        key, value = chunk.split("=", 1)
        if key == "source":
            parts.append(f"来源：{SOURCE_LABELS.get(value, value)}")
        elif key == "actor":
            parts.append("操作人：管理员" if value == "admin" else f"操作人：{value}")
        elif key == "kind":
            parts.append(f"原因：{KIND_LABELS.get(value, value)}")
        elif key == "iou":
            parts.append(f"换班单 #{value}")
        else:
            parts.append(chunk)
    return "；".join(parts)


@router.get("/departments/{dept_id}/events")
def list_events(
    dept_id: int,
    start: str = "",
    end: str = "",
    event_type: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=5, le=100),
    db: Session = Depends(get_db),
):
    _department(db, dept_id)
    range_start, range_end = _parse_range(start, end)

    conditions = [
        Slot.department_id == dept_id,
        Slot.day >= range_start,
        Slot.day <= range_end,
    ]
    if event_type:
        conditions.append(AssignmentEvent.event_type == event_type)

    total = db.scalar(
        select(func.count())
        .select_from(AssignmentEvent)
        .join(Assignment, Assignment.id == AssignmentEvent.assignment_id)
        .join(Slot, Slot.id == Assignment.slot_id)
        .where(*conditions)
    ) or 0

    rows = db.execute(
        select(AssignmentEvent, Assignment, Slot)
        .join(Assignment, Assignment.id == AssignmentEvent.assignment_id)
        .join(Slot, Slot.id == Assignment.slot_id)
        .where(*conditions)
        .order_by(AssignmentEvent.created_at.desc(), AssignmentEvent.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    person_ids = {assignment.person_id for _, assignment, _slot in rows}
    people = (
        {
            person.id: person
            for person in db.scalars(
                select(Person).where(Person.id.in_(person_ids))
            ).all()
        }
        if person_ids
        else {}
    )
    offices = {
        office.id: office
        for office in db.scalars(
            select(Office).where(Office.department_id == dept_id)
        ).all()
    }

    items = [
        {
            "id": record.id,
            "created_at": record.created_at.strftime("%Y-%m-%d %H:%M"),
            "event_type": record.event_type,
            "event_label": EVENT_LABELS.get(record.event_type, record.event_type),
            "person_name": (
                people[assignment.person_id].name
                if assignment.person_id in people
                else ""
            ),
            "day": slot.day.isoformat(),
            "weekday": weekday_cn(slot.day),
            "duty_type_label": DUTY_LABELS.get(slot.duty_type, slot.duty_type),
            "office_name": (
                offices[slot.office_id].name
                if slot.office_id in offices
                else ""
            ),
            "detail": _detail_text(record.detail),
        }
        for record, assignment, slot in rows
    ]

    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "event_types": [
            {"value": value, "label": label} for value, label in EVENT_LABELS.items()
        ],
    }


@router.get("/departments/{dept_id}/notices")
def list_notices(
    dept_id: int,
    start: str = "",
    end: str = "",
    status: str = "",
    channel: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=5, le=100),
    db: Session = Depends(get_db),
):
    _department(db, dept_id)
    range_start, range_end = _parse_range(start, end)

    conditions = [
        Slot.department_id == dept_id,
        Slot.day >= range_start,
        Slot.day <= range_end,
    ]
    if status:
        conditions.append(Notice.status == status)
    if channel:
        conditions.append(Notice.channel == channel)

    total = db.scalar(
        select(func.count())
        .select_from(Notice)
        .join(Assignment, Assignment.id == Notice.assignment_id)
        .join(Slot, Slot.id == Assignment.slot_id)
        .where(*conditions)
    ) or 0

    rows = db.execute(
        select(Notice, Assignment, Slot, Person)
        .join(Assignment, Assignment.id == Notice.assignment_id)
        .join(Slot, Slot.id == Assignment.slot_id)
        .outerjoin(Person, Person.id == Assignment.person_id)
        .where(*conditions)
        .order_by(Notice.send_at.desc(), Notice.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    items = [
        {
            "id": notice.id,
            "send_at": notice.send_at.strftime("%Y-%m-%d %H:%M"),
            "sent_at": notice.sent_at.strftime("%Y-%m-%d %H:%M")
            if notice.sent_at
            else "",
            "channel": notice.channel,
            "channel_label": CHANNEL_LABELS.get(notice.channel, notice.channel),
            "stage": notice.stage,
            "stage_label": STAGE_LABELS.get(notice.stage, notice.stage),
            "status": notice.status,
            "status_label": NOTICE_STATUS_LABELS.get(notice.status, notice.status),
            "person_name": person.name if person else "",
            "day": slot.day.isoformat(),
            "weekday": weekday_cn(slot.day),
            "duty_type_label": DUTY_LABELS.get(slot.duty_type, slot.duty_type),
            "attempts": notice.attempts,
            "error": notice.error,
        }
        for notice, _assignment, slot, person in rows
    ]

    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "statuses": [
            {"value": value, "label": label}
            for value, label in NOTICE_STATUS_LABELS.items()
        ],
        "channels": [
            {"value": value, "label": label}
            for value, label in CHANNEL_LABELS.items()
        ],
    }
