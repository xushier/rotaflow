from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..config import now, settings
from ..db import get_db
from ..models import CalendarDay, Department, HolidayDutyDay, ScheduleRule
from ..models import Assignment, Office, Person, Slot
from ..services.calendar import (
    CLEAN_MODE_LABELS,
    TYPE_LABELS,
    CalendarResolver,
    format_weekdays,
    get_schedule_rule,
    parse_calendar_csv,
    rule_to_dict,
    set_day_range,
    set_day_type,
    set_holiday_duty_range,
    toggle_holiday_duty,
    weekday_cn,
)
from ..services.planning import generate_slots, sync_calendar_days
from ..services.holidays import day_type_hint, holiday_name
from ..services.lunar import festival_of, lunar_label
from ..security import require_editor, require_user

router = APIRouter(
    prefix="/api/admin",
    tags=["admin-api"],
    dependencies=[Depends(require_user)],
)


class DayIn(BaseModel):
    day: date
    day_type: str


class RangeIn(BaseModel):
    start: date
    end: date
    day_type: str


class HolidayDutyIn(BaseModel):
    day: date


class HolidayDutyRangeIn(BaseModel):
    start: date
    end: date
    enabled: bool = True


class ScheduleRuleIn(BaseModel):
    duty_enabled: bool = True
    duty_weekdays: list[int] = [5]
    duty_rest_only: bool = True
    holiday_duty: bool = True
    clean_enabled: bool = True
    clean_mode: str = "first_workday"
    clean_weekdays: list[int] = [0]


def _department(db: Session, dept_id: int) -> Department:
    dept = db.get(Department, dept_id)
    if dept is None:
        raise HTTPException(status_code=404, detail="部门不存在")
    return dept


def _parse_range(start: str, end: str) -> tuple[date, date]:
    month_first, month_last = _month_bounds(now().date())
    try:
        range_start = date.fromisoformat(start) if start else month_first
        range_end = date.fromisoformat(end) if end else month_last
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="日期格式应为 YYYY-MM-DD") from exc
    if range_end < range_start:
        raise HTTPException(status_code=400, detail="结束日期不能早于开始日期")
    if (range_end - range_start).days > 120:
        raise HTTPException(status_code=400, detail="单次查询范围不能超过 120 天")
    return range_start, range_end


def _month_bounds(day: date) -> tuple[date, date]:
    first = day.replace(day=1)
    if first.month == 12:
        nxt = first.replace(year=first.year + 1, month=1)
    else:
        nxt = first.replace(month=first.month + 1)
    return first, nxt - timedelta(days=1)


def _source_label(row: CalendarDay | None, is_global: bool) -> str:
    if row is None:
        return "内置日历"
    if row.note == "CSV导入":
        return "CSV 导入"
    if row.source == "demo":
        return "内置示例"
    return "全局日历" if is_global else "手工设置"


def _source_kind(row: CalendarDay | None) -> str:
    """builtin=内置日历，其余表示覆盖默认规则的自定义来源。"""
    if row is None:
        return "builtin"
    if row.note == "CSV导入":
        return "csv"
    if row.source == "demo":
        return "builtin"
    return "manual"


@router.get("/departments/{dept_id}/calendar")
def calendar_view(
    dept_id: int, start: str = "", end: str = "", db: Session = Depends(get_db)
):
    dept = _department(db, dept_id)
    range_start, range_end = _parse_range(start, end)

    rows = db.scalars(
        select(CalendarDay).where(
            CalendarDay.day >= range_start,
            CalendarDay.day <= range_end,
            (CalendarDay.department_id == dept_id)
            | (CalendarDay.department_id.is_(None)),
        )
    ).all()
    dept_rows = {row.day: row for row in rows if row.department_id == dept_id}
    global_rows = {row.day: row for row in rows if row.department_id is None}
    duty_days = set(
        db.scalars(
            select(HolidayDutyDay.day).where(
                HolidayDutyDay.department_id == dept_id,
                HolidayDutyDay.enabled.is_(True),
                HolidayDutyDay.day >= range_start,
                HolidayDutyDay.day <= range_end,
            )
        ).all()
    )

    resolver = CalendarResolver(db, dept_id, range_start, range_end)
    today = now().date()

    # 当月已排班人员：用于日历回溯历史值班 / 值日
    assignee_rows = db.execute(
        select(Slot.day, Slot.duty_type, Office.name, Person.name, Assignment.status)
        .join(Assignment, Assignment.id == Slot.current_assignment_id)
        .outerjoin(Office, Office.id == Slot.office_id)
        .outerjoin(Person, Person.id == Assignment.person_id)
        .where(
            Slot.department_id == dept_id,
            Slot.day >= range_start,
            Slot.day <= range_end,
            Slot.status != "deleted",
            Assignment.status.in_(("pending", "confirmed", "auto_accepted")),
        )
    ).all()
    assignees: dict[date, list[dict]] = {}
    for slot_day, duty_type, office_name, person_name, assign_status in assignee_rows:
        assignees.setdefault(slot_day, []).append(
            {
                "duty_type": duty_type,
                "duty_type_label": "值班" if duty_type == "duty" else "值日",
                "office_name": office_name or "",
                "person_name": person_name or "",
                "status": assign_status,
            }
        )

    items = []
    counts = {"work": 0, "rest": 0, "holiday": 0}
    custom_count = 0
    holiday_duty_count = 0
    day = range_start
    while day <= range_end:
        day_type = resolver.day_type(day)
        counts[day_type] = counts.get(day_type, 0) + 1
        row = dept_rows.get(day)
        if row is not None:
            custom_count += 1
        source_row = row or global_rows.get(day)
        global_row = global_rows.get(day)
        base_type = (
            global_row.day_type if global_row else day_type_hint(day)
        )
        holiday_duty = (
            resolver.holiday_duty_enabled(day)
            if day_type == "holiday"
            else day in duty_days
        )
        if day_type == "holiday" and holiday_duty:
            holiday_duty_count += 1
        items.append(
            {
                "day": day.isoformat(),
                "weekday": weekday_cn(day),
                "day_type": day_type,
                "day_type_label": TYPE_LABELS.get(day_type, day_type),
                "base_type": base_type,
                "base_type_label": TYPE_LABELS.get(base_type, base_type),
                "source": _source_label(row, row is None and global_row is not None),
                "source_kind": _source_kind(row),
                "note": source_row.note if source_row else "",
                "overridden": row is not None,
                "lunar": lunar_label(day),
                "festival": festival_of(day),
                "holiday_name": holiday_name(day),
                "is_work": day_type == "work",
                "is_clean": resolver.is_clean(day),
                "is_duty": resolver.is_duty(day),
                "holiday_duty": holiday_duty,
                "is_past": day < today,
                "assignees": sorted(
                    assignees.get(day, []),
                    key=lambda row: (row["duty_type"] != "duty", row["office_name"]),
                ),
            }
        )
        day += timedelta(days=1)

    return {
        "department": {"id": dept.id, "name": dept.name},
        "range": {"start": range_start.isoformat(), "end": range_end.isoformat()},
        "items": items,
        "summary": {
            "work": counts.get("work", 0),
            "rest": counts.get("rest", 0),
            "holiday": counts.get("holiday", 0),
            "custom": custom_count,
            "holiday_duty": holiday_duty_count,
        },
    }


@router.put(
    "/departments/{dept_id}/calendar/day", dependencies=[Depends(require_editor)]
)
def update_day(dept_id: int, payload: DayIn, db: Session = Depends(get_db)):
    _department(db, dept_id)
    if payload.day_type not in TYPE_LABELS:
        raise HTTPException(status_code=400, detail="日期类型无效")

    set_day_type(db, dept_id, payload.day, payload.day_type)
    db.flush()
    stats = {"created": 0, "restored": 0, "assigned": 0, "unfilled": 0, "cancelled": 0}
    if payload.day >= now().date():
        stats = sync_calendar_days(db, dept_id, payload.day, payload.day)
    else:
        db.commit()
    return {"ok": True, **stats}


@router.put(
    "/departments/{dept_id}/calendar/range", dependencies=[Depends(require_editor)]
)
def update_range(dept_id: int, payload: RangeIn, db: Session = Depends(get_db)):
    _department(db, dept_id)
    if payload.day_type not in TYPE_LABELS:
        raise HTTPException(status_code=400, detail="日期类型无效")
    if payload.end < payload.start:
        raise HTTPException(status_code=400, detail="结束日期不能早于开始日期")
    if (payload.end - payload.start).days > 120:
        raise HTTPException(status_code=400, detail="单次设置范围不能超过 120 天")

    count = set_day_range(db, dept_id, payload.start, payload.end, payload.day_type)
    db.flush()
    today = now().date()
    stats = {"created": 0, "restored": 0, "assigned": 0, "unfilled": 0, "cancelled": 0}
    if payload.end >= today:
        stats = sync_calendar_days(db, dept_id, max(payload.start, today), payload.end)
    else:
        db.commit()
    return {"ok": True, "days": count, **stats}


@router.delete(
    "/departments/{dept_id}/calendar/day", dependencies=[Depends(require_editor)]
)
def reset_day(dept_id: int, day: str, db: Session = Depends(get_db)):
    _department(db, dept_id)
    try:
        target = date.fromisoformat(day)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="日期格式应为 YYYY-MM-DD") from exc

    db.execute(
        delete(CalendarDay).where(
            CalendarDay.department_id == dept_id, CalendarDay.day == target
        )
    )
    db.flush()
    stats = {"created": 0, "restored": 0, "assigned": 0, "unfilled": 0, "cancelled": 0}
    if target >= now().date():
        stats = sync_calendar_days(db, dept_id, target, target)
    else:
        db.commit()
    return {"ok": True, **stats}


@router.put(
    "/departments/{dept_id}/calendar/holiday-duty",
    dependencies=[Depends(require_editor)],
)
def update_holiday_duty(
    dept_id: int, payload: HolidayDutyIn, db: Session = Depends(get_db)
):
    _department(db, dept_id)
    enabled = toggle_holiday_duty(db, dept_id, payload.day)
    db.flush()
    stats = {"created": 0, "restored": 0, "assigned": 0, "unfilled": 0, "cancelled": 0}
    if payload.day >= now().date():
        stats = sync_calendar_days(db, dept_id, payload.day, payload.day)
    else:
        db.commit()
    return {"ok": True, "enabled": enabled, **stats}


@router.put(
    "/departments/{dept_id}/calendar/holiday-duty-range",
    dependencies=[Depends(require_editor)],
)
def update_holiday_duty_range(
    dept_id: int, payload: HolidayDutyRangeIn, db: Session = Depends(get_db)
):
    _department(db, dept_id)
    if payload.end < payload.start:
        raise HTTPException(status_code=400, detail="结束日期不能早于开始日期")
    if (payload.end - payload.start).days > 60:
        raise HTTPException(status_code=400, detail="单次设置范围不能超过 60 天")
    count = set_holiday_duty_range(
        db, dept_id, payload.start, payload.end, payload.enabled
    )
    db.flush()
    today = now().date()
    stats = {"created": 0, "restored": 0, "assigned": 0, "unfilled": 0, "cancelled": 0}
    if payload.end >= today:
        stats = sync_calendar_days(db, dept_id, max(payload.start, today), payload.end)
    else:
        db.commit()
    return {"ok": True, "days": count, "enabled": payload.enabled, **stats}


@router.get("/departments/{dept_id}/schedule-rule")
def read_schedule_rule(dept_id: int, db: Session = Depends(get_db)):
    _department(db, dept_id)
    return {
        "department": {"id": dept_id},
        "clean_mode_labels": CLEAN_MODE_LABELS,
        **rule_to_dict(get_schedule_rule(db, dept_id)),
    }


@router.put(
    "/departments/{dept_id}/schedule-rule",
    dependencies=[Depends(require_editor)],
)
def update_schedule_rule(
    dept_id: int, payload: ScheduleRuleIn, db: Session = Depends(get_db)
):
    _department(db, dept_id)

    duty_days = sorted(set(payload.duty_weekdays))
    clean_days = sorted(set(payload.clean_weekdays))
    if any(day < 0 or day > 6 for day in duty_days + clean_days):
        raise HTTPException(status_code=400, detail="星期取值应为 0-6")
    if payload.clean_mode not in CLEAN_MODE_LABELS:
        raise HTTPException(status_code=400, detail="值日规则无效")
    if payload.duty_enabled and not duty_days:
        raise HTTPException(status_code=400, detail="请至少选择一个值班日")
    if (
        payload.clean_enabled
        and payload.clean_mode == "weekday"
        and not clean_days
    ):
        raise HTTPException(status_code=400, detail="请至少选择一个值日星期")

    rule = get_schedule_rule(db, dept_id)
    if rule is None:
        rule = ScheduleRule(department_id=dept_id)
        db.add(rule)
    rule.duty_enabled = payload.duty_enabled
    rule.duty_weekdays = format_weekdays(duty_days)
    rule.duty_rest_only = payload.duty_rest_only
    rule.holiday_duty = payload.holiday_duty
    rule.clean_enabled = payload.clean_enabled
    rule.clean_mode = payload.clean_mode
    rule.clean_weekdays = format_weekdays(clean_days)
    db.flush()

    # 规则变化后按新规则补齐未来班次，并取消不再适用的班次
    today = now().date()
    stats = generate_slots(
        db, dept_id, today, today + timedelta(days=settings.plan_horizon_days)
    )
    return {
        "ok": True,
        "created": stats["created"],
        "restored": stats["restored"],
        "assigned": stats["assigned"],
        "unfilled": stats["unfilled"],
        "cancelled": stats["cancelled"],
        **rule_to_dict(rule),
    }


@router.post(
    "/departments/{dept_id}/calendar/import", dependencies=[Depends(require_editor)]
)
async def import_calendar(
    dept_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    _department(db, dept_id)
    raw = await file.read()
    try:
        rows, skipped = parse_calendar_csv(raw)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"解析失败：{exc}") from exc
    if not rows:
        raise HTTPException(status_code=400, detail="文件中没有可导入的日期")

    for day, kind in rows:
        set_day_type(db, dept_id, day, kind, note="CSV导入")
    db.flush()

    today = now().date()
    span_start = max(min(day for day, _ in rows), today)
    span_end = max(day for day, _ in rows)
    stats = {"created": 0, "restored": 0, "assigned": 0, "unfilled": 0, "cancelled": 0}
    if span_end >= span_start:
        stats = sync_calendar_days(db, dept_id, span_start, span_end)
    else:
        db.commit()
    return {
        "ok": True,
        "imported": len(rows),
        "skipped": skipped,
        **stats,
    }
