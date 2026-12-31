from __future__ import annotations

import csv
import io
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import CalendarDay, HolidayDutyDay, ScheduleRule
from .holidays import day_type_hint

WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

TYPE_LABELS = {"work": "工作日", "rest": "休息日", "holiday": "节假日"}

CLEAN_MODE_LABELS = {
    "first_workday": "每周第一个工作日",
    "every_workday": "每个工作日",
    "weekday": "指定星期",
}

# 新建或未配置部门时使用的默认规则：周六值班（仅休息日），每周第一个工作日值日
DEFAULT_RULE = {
    "duty_enabled": True,
    "duty_weekdays": "5",
    "duty_rest_only": True,
    "holiday_duty": True,
    "clean_enabled": True,
    "clean_mode": "first_workday",
    "clean_weekdays": "0",
}


def weekday_cn(day: date) -> str:
    return WEEKDAYS[day.weekday()]


def parse_weekdays(value: str) -> set[int]:
    """解析逗号分隔的星期配置（0=周一），忽略非法值。"""
    result: set[int] = set()
    for part in (value or "").split(","):
        part = part.strip()
        if part.isdigit() and 0 <= int(part) <= 6:
            result.add(int(part))
    return result


def format_weekdays(days: list[int] | set[int]) -> str:
    return ",".join(str(day) for day in sorted(set(days)))


def weekdays_label(days: list[int] | set[int]) -> str:
    labels = [WEEKDAYS[day] for day in sorted(set(days))]
    return "、".join(labels) if labels else "未指定"


def get_schedule_rule(db: Session, department_id: int) -> ScheduleRule | None:
    return db.scalar(
        select(ScheduleRule).where(ScheduleRule.department_id == department_id)
    )


def rule_to_dict(rule: ScheduleRule | None) -> dict:
    """返回部门的生效规则；未配置时给出默认值。"""
    if rule is None:
        return {
            "duty_enabled": DEFAULT_RULE["duty_enabled"],
            "duty_weekdays": sorted(parse_weekdays(DEFAULT_RULE["duty_weekdays"])),
            "duty_rest_only": DEFAULT_RULE["duty_rest_only"],
            "holiday_duty": DEFAULT_RULE["holiday_duty"],
            "clean_enabled": DEFAULT_RULE["clean_enabled"],
            "clean_mode": DEFAULT_RULE["clean_mode"],
            "clean_weekdays": sorted(parse_weekdays(DEFAULT_RULE["clean_weekdays"])),
        }
    return {
        "duty_enabled": rule.duty_enabled,
        "duty_weekdays": sorted(parse_weekdays(rule.duty_weekdays)),
        "duty_rest_only": rule.duty_rest_only,
        "holiday_duty": rule.holiday_duty,
        "clean_enabled": rule.clean_enabled,
        "clean_mode": rule.clean_mode,
        "clean_weekdays": sorted(parse_weekdays(rule.clean_weekdays)),
    }


class CalendarResolver:
    """优先部门覆盖，其次全局日历，最后使用内置日历（法定节假日 + 周末）。"""

    def __init__(self, db: Session, department_id: int, start: date, end: date):
        self.department_id = department_id
        # 向前多取 14 天，便于判断「前一天是否为休息日 / 假期」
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
        self.duty_off_days = set(
            db.scalars(
                select(HolidayDutyDay.day).where(
                    HolidayDutyDay.department_id == department_id,
                    HolidayDutyDay.enabled.is_(False),
                    HolidayDutyDay.day >= start,
                    HolidayDutyDay.day <= end,
                )
            ).all()
        )

        rule = get_schedule_rule(db, department_id)
        self.duty_enabled = rule.duty_enabled if rule else True
        self.duty_weekdays = (
            parse_weekdays(rule.duty_weekdays) if rule else parse_weekdays("5")
        )
        self.duty_rest_only = rule.duty_rest_only if rule else True
        self.holiday_duty = rule.holiday_duty if rule else True
        self.clean_enabled = rule.clean_enabled if rule else True
        self.clean_mode = rule.clean_mode if rule else "first_workday"
        if self.clean_mode not in CLEAN_MODE_LABELS:
            self.clean_mode = "first_workday"
        self.clean_weekdays = (
            parse_weekdays(rule.clean_weekdays) if rule else parse_weekdays("0")
        )

    def day_type(self, day: date) -> str:
        if day in self.dept:
            return self.dept[day]
        if day in self.global_:
            return self.global_[day]
        return day_type_hint(day)

    def is_duty(self, day: date) -> bool:
        if not self.duty_enabled:
            return False
        kind = self.day_type(day)
        if kind == "holiday":
            # 默认假期每天安排值班，可在日历上按天关闭；规则关闭时仍按天手动开启
            if self.holiday_duty:
                return day not in self.duty_off_days
            return day in self.duty_days
        if day.weekday() not in self.duty_weekdays:
            return False
        if self.duty_rest_only:
            # 仅在休息日安排；调休上班的周六等按工作日处理，不排值班
            return kind == "rest"
        return True

    def holiday_duty_enabled(self, day: date) -> bool:
        """节假日当天是否安排值班（用于日历展示与开关）。"""
        return day not in self.duty_off_days if self.holiday_duty else day in self.duty_days

    def is_clean(self, day: date) -> bool:
        """值日：默认每周第一个工作日，遇假期顺延；也可按工作日或指定星期。"""
        if not self.clean_enabled or self.day_type(day) != "work":
            return False
        if self.clean_mode == "every_workday":
            return True
        if self.clean_mode == "weekday":
            return day.weekday() in self.clean_weekdays
        if day.weekday() == 0:
            return True
        return self.day_type(day - timedelta(days=1)) != "work"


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
    rule = get_schedule_rule(db, department_id)
    default_on = rule.holiday_duty if rule else True
    row = db.scalar(
        select(HolidayDutyDay).where(
            HolidayDutyDay.department_id == department_id, HolidayDutyDay.day == day
        )
    )
    if row:
        row.enabled = not row.enabled
        return row.enabled
    db.add(HolidayDutyDay(department_id=department_id, day=day, enabled=not default_on))
    return not default_on


def set_holiday_duty_range(
    db: Session, department_id: int, start: date, end: date, enabled: bool
) -> int:
    """整段假期统一开启/关闭值班。"""
    count = 0
    day = start
    while day <= end:
        row = db.scalar(
            select(HolidayDutyDay).where(
                HolidayDutyDay.department_id == department_id,
                HolidayDutyDay.day == day,
            )
        )
        if row:
            row.enabled = enabled
        else:
            db.add(
                HolidayDutyDay(department_id=department_id, day=day, enabled=enabled)
            )
        count += 1
        day += timedelta(days=1)
    return count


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

