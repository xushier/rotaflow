from __future__ import annotations

import csv
import io
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import CalendarDay, HolidayDutyDay

WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

TYPE_LABELS = {"work": "工作日", "rest": "休息日", "holiday": "节假日"}


def weekday_cn(day: date) -> str:
    return WEEKDAYS[day.weekday()]


class CalendarResolver:
    """优先部门覆盖，其次全局日历，最后按周末推断。"""

    def __init__(self, db: Session, department_id: int, start: date, end: date):
        self.department_id = department_id
        # 向前多取 14 天，便于判断「假期后的第一个工作日」
        rows = db.scalars(
            select(CalendarDay).where(
                CalendarDay.day >= start - timedelta(days=14),
                CalendarDay.day <= end,
                (CalendarDay.department_id == department_id)
                | (CalendarDay.department_id.is_(None)),
            )
        ).all()
        self.dept: dict[date, str] = {}
        self.global_: dict[date, str] = {}
        for row in rows:
            target = self.dept if row.department_id == department_id else self.global_
            target[row.day] = row.day_type

        self.duty_days = set(
            db.scalars(
                select(HolidayDutyDay.day).where(
                    HolidayDutyDay.department_id == department_id,
                    HolidayDutyDay.enabled.is_(True),
                    HolidayDutyDay.day >= start,
                    HolidayDutyDay.day <= end,
                )
            ).all()
        )

    def day_type(self, day: date) -> str:
        if day in self.dept:
            return self.dept[day]
        if day in self.global_:
            return self.global_[day]
        return "rest" if day.weekday() >= 5 else "work"

    def is_duty(self, day: date) -> bool:
        kind = self.day_type(day)
        if kind == "rest":
            # 周末默认只在周六安排值班，周日不排班；
            # 工作日被手工标记为休息日时仍然安排值班
            return day.weekday() != 6
        if kind == "holiday":
            return day in self.duty_days
        return False

    def is_clean(self, day: date) -> bool:
        """值日：仅在周六与假期后的第一个工作日安排。"""
        kind = self.day_type(day)
        if kind == "rest":
            return day.weekday() == 5
        if kind != "work":
            return False
        # 向前回溯（跳过休息日），确认是否紧接假期
        cursor = day - timedelta(days=1)
        for _ in range(14):
            prev = self.day_type(cursor)
            if prev == "holiday":
                return True
            if prev == "work":
                return False
            cursor -= timedelta(days=1)
        return False


def set_day_type(
    db: Session, department_id: int, day: date, day_type: str, note: str = ""
) -> None:
    row = db.scalar(
        select(CalendarDay).where(
            CalendarDay.department_id == department_id, CalendarDay.day == day
        )
    )
    if row:
        row.day_type = day_type
        row.note = note
        row.source = "manual"
    else:
        db.add(
            CalendarDay(
                department_id=department_id,
                day=day,
                day_type=day_type,
                source="manual",
                note=note,
            )
        )


def set_day_range(
    db: Session, department_id: int, start: date, end: date, day_type: str
) -> int:
    count = 0
    day = start
    while day <= end:
        set_day_type(db, department_id, day, day_type)
        count += 1
        day += timedelta(days=1)
    return count


def toggle_holiday_duty(db: Session, department_id: int, day: date) -> bool:
    row = db.scalar(
        select(HolidayDutyDay).where(
            HolidayDutyDay.department_id == department_id, HolidayDutyDay.day == day
        )
    )
    if row:
        row.enabled = not row.enabled
        return row.enabled
    db.add(HolidayDutyDay(department_id=department_id, day=day, enabled=True))
    return True


def parse_calendar_csv(raw: bytes) -> tuple[list[tuple[date, str]], int]:
    """解析 CSV：列 date,type（也接受 日期,类型）。返回 (日期列表, 跳过行数)。"""
    text = None
    for encoding in ("utf-8-sig", "gbk", "utf-8"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError("无法识别文件编码，请使用 UTF-8 或 GBK")

    type_map = {
        "work": "work",
        "工作日": "work",
        "上班": "work",
        "调休上班": "work",
        "rest": "rest",
        "休息": "rest",
        "休息日": "rest",
        "weekend": "rest",
        "holiday": "holiday",
        "节假日": "holiday",
        "法定节假日": "holiday",
        "放假": "holiday",
    }

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ValueError("CSV 缺少表头")
    fields = {str(name).strip().lower(): name for name in reader.fieldnames}
    date_key = fields.get("date") or fields.get("day") or fields.get("日期")
    type_key = fields.get("type") or fields.get("类型")
    if not date_key or not type_key:
        raise ValueError("CSV 需要包含 date/日期 与 type/类型 两列")

    rows: list[tuple[date, str]] = []
    skipped = 0
    for row in reader:
        raw_day = str(row.get(date_key, "")).strip()
        raw_type = str(row.get(type_key, "")).strip()
        if not raw_day or not raw_type:
            skipped += 1
            continue
        try:
            day = date.fromisoformat(raw_day.replace("/", "-"))
        except ValueError:
            skipped += 1
            continue
        kind = type_map.get(raw_type.lower())
        if not kind:
            skipped += 1
            continue
        rows.append((day, kind))
    return rows, skipped


def import_calendar_csv(db: Session, department_id: int, raw: bytes) -> tuple[int, int]:
    """导入 CSV 并写入部门日历。返回 (成功天数, 跳过行数)。"""
    rows, skipped = parse_calendar_csv(raw)
    for day, kind in rows:
        set_day_type(db, department_id, day, kind, note="CSV导入")
    return len(rows), skipped

