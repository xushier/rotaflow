from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import now, settings
from ..db import get_db
from ..models import Assignment, Department, Office, Person, Slot
from ..services.calendar import weekday_cn
from ..services.lunar import festival_of, lunar_label
from .api_app import get_app_setting

router = APIRouter(prefix="/api/board", tags=["board"])

# 值班 / 值日各展示未来多少次
BOARD_LIMIT = 8

STATUS_LABELS = {
    "pending": "待确认",
    "confirmed": "已确认",
    "auto_accepted": "已默认接受",
}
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
CANCELLED_SLOT_STATUS = ("deleted", "cancelled", "cancelled_calendar")


def mask_phone(phone: str) -> str:
    """手机号脱敏：138****8000；位数不足时保留首尾各一位。"""
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    if len(digits) >= 7:
        return f"{digits[:3]}****{digits[-4:]}"
    if len(digits) > 2:
        return f"{digits[:1]}{'*' * (len(digits) - 2)}{digits[-1]}"
    return "*" * len(digits)


def _check_token(token: str, header_token: str) -> None:
    expected = settings.board_token.strip()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="展示页未启用：请在部署环境配置 BOARD_TOKEN",
        )
    given = (token or header_token or "").strip()
    if not given or not secrets.compare_digest(given, expected):
        raise HTTPException(status_code=403, detail="访问令牌无效")


@router.get("")
def board_view(
    token: str = Query("", description="展示页访问令牌"),
    dept: int | None = Query(None, description="部门 ID，留空取第一个启用部门"),
    x_board_token: str = Header("", alias="X-Board-Token"),
    db: Session = Depends(get_db),
):
    _check_token(token, x_board_token)

    departments = db.scalars(
        select(Department).where(Department.active.is_(True)).order_by(Department.id)
    ).all()
    if not departments:
        raise HTTPException(status_code=404, detail="尚未创建部门")

    department = next((item for item in departments if item.id == dept), None)
    if dept is not None and department is None:
        raise HTTPException(status_code=404, detail="部门不存在或已停用")
    if department is None:
        department = departments[0]

    today = now().date()
    rows = db.execute(
        select(
            Slot.id,
            Slot.day,
            Slot.duty_type,
            Office.name,
            Person.name,
            Person.phone,
            Assignment.status,
            Assignment.source,
            Assignment.note,
        )
        .join(Assignment, Assignment.id == Slot.current_assignment_id)
        .outerjoin(Office, Office.id == Slot.office_id)
        .outerjoin(Person, Person.id == Assignment.person_id)
        .where(
            Slot.department_id == department.id,
            Slot.day >= today,
            Slot.status.notin_(CANCELLED_SLOT_STATUS),
            Assignment.status.in_(tuple(STATUS_LABELS)),
        )
        .order_by(Slot.day, Slot.id)
    ).all()

    buckets: dict[str, list[dict]] = {"duty": [], "clean": []}
    for (
        slot_id,
        day,
        duty_type,
        office_name,
        person_name,
        phone,
        status,
        source,
        note,
    ) in rows:
        bucket = buckets.get(duty_type)
        if bucket is None or len(bucket) >= BOARD_LIMIT:
            continue
        bucket.append(
            {
                "id": slot_id,
                "day": day.isoformat(),
                "day_label": day.strftime("%m.%d"),
                "month_day": f"{day.month}月{day.day}日",
                "weekday": weekday_cn(day),
                "days_until": (day - today).days,
                "duty_type": duty_type,
                "duty_type_label": DUTY_LABELS[duty_type],
                "office_name": office_name or "",
                "scope_label": office_name or "全部门",
                "person_name": person_name or "",
                "phone": mask_phone(phone),
                "status": status,
                "status_label": STATUS_LABELS.get(status, status),
                "source_label": SOURCE_LABELS.get(source, source),
                "note": note or "",
                "lunar": lunar_label(day),
                "festival": festival_of(day),
            }
        )

    app_setting = get_app_setting(db)
    return {
        "app_name": app_setting.name or settings.app_name,
        "today": today.isoformat(),
        "generated_at": now().strftime("%Y-%m-%d %H:%M:%S"),
        "departments": [{"id": item.id, "name": item.name} for item in departments],
        "department": {"id": department.id, "name": department.name},
        "duty": buckets["duty"],
        "clean": buckets["clean"],
    }
