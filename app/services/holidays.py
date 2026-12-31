"""内置法定节假日（推算）。

按《全国年节及纪念日放假办法》的法定节假日日期推算，并把紧邻假期、连续相连的
周末并入假期。调休上班日无法推算，可在日历里手动标记为工作日或通过 CSV 导入。
"""

from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache

from .lunar import lunar_to_solar, qingming_day

_CHUNJIE_DAYS = 3  # 正月初一至初三


def _statutory_days(year: int) -> list[tuple[date, str]]:
    items: list[tuple[date, str]] = [(date(year, 1, 1), "元旦")]

    spring = lunar_to_solar(year, 1, 1)
    if spring is not None:
        items.append((spring - timedelta(days=1), "春节"))
        for offset in range(_CHUNJIE_DAYS):
            items.append((spring + timedelta(days=offset), "春节"))

    items.append((qingming_day(year), "清明节"))
    items.append((date(year, 5, 1), "劳动节"))
    if year >= 2025:
        items.append((date(year, 5, 2), "劳动节"))

    for month, day, name in ((5, 5, "端午节"), (8, 15, "中秋节")):
        target = lunar_to_solar(year, month, day)
        if target is not None:
            items.append((target, name))

    for offset in range(3):
        items.append((date(year, 10, 1) + timedelta(days=offset), "国庆节"))
    return items


@lru_cache(maxsize=16)
def _holiday_names(year: int) -> dict[date, str]:
    names: dict[date, list[str]] = {}
    for day, name in _statutory_days(year):
        bucket = names.setdefault(day, [])
        if name not in bucket:
            bucket.append(name)

    result = {day: "、".join(value) for day, value in names.items()}
    # 把与假期相连的周末并入假期，形成连续的放假区间
    for day, name in list(result.items()):
        for step in (-1, 1):
            cursor = day + timedelta(days=step)
            while cursor.weekday() >= 5:
                result.setdefault(cursor, name)
                cursor += timedelta(days=step)
    return result


def holiday_name(day: date) -> str:
    """法定节假日名称（含并假后的周末），非假期返回空字符串。"""
    return _holiday_names(day.year).get(day, "")


def is_holiday(day: date) -> bool:
    return day in _holiday_names(day.year)


def day_type_hint(day: date) -> str:
    """内置日历给出的日期类型：holiday / rest / work。"""
    if is_holiday(day):
        return "holiday"
    return "rest" if day.weekday() >= 5 else "work"
