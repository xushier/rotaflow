"""内置农历（1900-2099）：农历日期、传统节日与清明节气。

数据按农历年编码为整数：
- 低 4 位：闰月月份，0 表示无闰月；
- 第 4 位：闰月是否为大月（30 天）；
- 第 5-16 位：正月至十二月是否为大月。
"""

from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache

_BASE = date(1900, 1, 31)  # 农历 1900 年正月初一
_MIN_YEAR = 1900
_MAX_YEAR = 2099

_LUNAR_INFO = [
    0x17A48, 0x0EA40, 0x1D4A0, 0x16545, 0x0C960, 0x15360, 0x154D4, 0x0AD40,
    0x16B20, 0x17542, 0x0EA40, 0x1B4A6, 0x164A0, 0x14960, 0x14975, 0x055A0,
    0x0AD60, 0x0B6A2, 0x1B520, 0x1D257, 0x1D240, 0x1A4A0, 0x1A5A5, 0x14AC0,
    0x056C0, 0x15AB4, 0x0DA80, 0x1D520, 0x1E942, 0x1D240, 0x0D4C6, 0x0A560,
    0x14AE0, 0x12AD5, 0x16B40, 0x0DA80, 0x0EC33, 0x0E920, 0x16277, 0x15260,
    0x0A560, 0x0A376, 0x155A0, 0x0AD40, 0x1B4B4, 0x17480, 0x16920, 0x1A962,
    0x152A0, 0x155A7, 0x0A6C0, 0x155A0, 0x15955, 0x0B640, 0x1B4A0, 0x1D453,
    0x1A940, 0x0B2A8, 0x152E0, 0x0AAC0, 0x0AEA6, 0x15AA0, 0x0DA40, 0x0EAA4,
    0x1D4A0, 0x0C940, 0x0C9E3, 0x15360, 0x15B47, 0x0AD40, 0x16D20, 0x17645,
    0x16A40, 0x164A0, 0x16564, 0x14960, 0x15568, 0x055A0, 0x0ADA0, 0x0B536,
    0x1B520, 0x1B240, 0x1D2A4, 0x1A4A0, 0x1C9AA, 0x14AC0, 0x056C0, 0x05EA6,
    0x0DAA0, 0x1D520, 0x1EA45, 0x1D240, 0x1A4C0, 0x0A5C3, 0x14AE0, 0x15AC8,
    0x06B40, 0x0DAA0, 0x16D25, 0x0E920, 0x0D260, 0x15364, 0x0A560, 0x14B60,
    0x155C2, 0x0AD40, 0x1BAA7, 0x17480, 0x16920, 0x1AA65, 0x152A0, 0x0A5A0,
    0x0ABA4, 0x156A0, 0x17549, 0x0BA40, 0x1B4A0, 0x1D156, 0x1A940, 0x192A0,
    0x153C4, 0x0AAC0, 0x156A0, 0x15B42, 0x0DA40, 0x0ECA6, 0x0E4A0, 0x0C960,
    0x0CAE5, 0x19560, 0x0AB40, 0x0ADC3, 0x16D20, 0x1EA4B, 0x16A40, 0x164A0,
    0x1A176, 0x14960, 0x09560, 0x05765, 0x0B5A0, 0x16D40, 0x1B542, 0x1B240,
    0x1D4A7, 0x1A4A0, 0x14AA0, 0x149B5, 0x096C0, 0x0B6A0, 0x0DA53, 0x1D920,
    0x1F248, 0x1D240, 0x1A4C0, 0x0A2D6, 0x14AE0, 0x0AAC0, 0x06CB4, 0x0EAA0,
    0x0E920, 0x0E963, 0x0D260, 0x15567, 0x0A560, 0x14B60, 0x15745, 0x0AD40,
    0x16CA0, 0x17544, 0x16940, 0x1B2A8, 0x152A0, 0x0A5A0, 0x0ADA6, 0x156A0,
    0x0B540, 0x0BAA4, 0x1B4A0, 0x1A940, 0x1C9A3, 0x192C0, 0x199C7, 0x0AAC0,
    0x156A0, 0x15A55, 0x0DA40, 0x1D4A0, 0x0E544, 0x0D160, 0x0D2E8, 0x09560,
    0x0AB60, 0x0AAD6, 0x16D40, 0x0EA40, 0x172A4, 0x168A0, 0x15160, 0x149E2,
]

_MONTH_NAMES = [
    "正月",
    "二月",
    "三月",
    "四月",
    "五月",
    "六月",
    "七月",
    "八月",
    "九月",
    "十月",
    "冬月",
    "腊月",
]

_DAY_NAMES = [
    "初一",
    "初二",
    "初三",
    "初四",
    "初五",
    "初六",
    "初七",
    "初八",
    "初九",
    "初十",
    "十一",
    "十二",
    "十三",
    "十四",
    "十五",
    "十六",
    "十七",
    "十八",
    "十九",
    "二十",
    "廿一",
    "廿二",
    "廿三",
    "廿四",
    "廿五",
    "廿六",
    "廿七",
    "廿八",
    "廿九",
    "三十",
]

# 农历节日：(月, 日) -> 名称
_LUNAR_FESTIVALS = {
    (1, 1): "春节",
    (1, 15): "元宵节",
    (2, 2): "龙抬头",
    (5, 5): "端午节",
    (7, 7): "七夕节",
    (7, 15): "中元节",
    (8, 15): "中秋节",
    (9, 9): "重阳节",
    (12, 8): "腊八节",
    (12, 23): "小年",
}

# 公历节日：(月, 日) -> 名称
_SOLAR_FESTIVALS = {
    (1, 1): "元旦",
    (3, 8): "妇女节",
    (5, 1): "劳动节",
    (5, 4): "青年节",
    (6, 1): "儿童节",
    (9, 10): "教师节",
    (10, 1): "国庆节",
}


@lru_cache(maxsize=256)
def _months_of(year: int) -> tuple[tuple[int, int, bool], ...]:
    """返回该农历年的月份列表：(月, 天数, 是否闰月)。"""
    info = _LUNAR_INFO[year - _MIN_YEAR]
    leap_month = info & 0xF
    leap_days = 30 if info & 0x10 else 29
    months: list[tuple[int, int, bool]] = []
    for month in range(1, 13):
        months.append(
            (month, 30 if info & (1 << (5 + month - 1)) else 29, False)
        )
        if leap_month == month:
            months.append((month, leap_days, True))
    return tuple(months)


def lunar_to_solar(
    year: int, month: int, day: int, is_leap: bool = False
) -> date | None:
    """农历日期转公历；超出 1900-2099 或日期不存在时返回 None。"""
    if year < _MIN_YEAR or year > _MAX_YEAR:
        return None
    offset = 0
    for index in range(_MIN_YEAR, year):
        offset += sum(days for _, days, _ in _months_of(index))
    for item_month, days, item_leap in _months_of(year):
        if item_month == month and item_leap == is_leap:
            if day < 1 or day > days:
                return None
            return _BASE + timedelta(days=offset + day - 1)
        offset += days
    return None


def solar_to_lunar(day: date) -> tuple[int, int, int, bool] | None:
    """公历转农历：(年, 月, 日, 是否闰月)；超出范围返回 None。"""
    offset = (day - _BASE).days
    if offset < 0:
        return None
    year = _MIN_YEAR
    months: tuple[tuple[int, int, bool], ...] = ()
    while year <= _MAX_YEAR:
        months = _months_of(year)
        total = sum(days for _, days, _ in months)
        if offset < total:
            break
        offset -= total
        year += 1
    if year > _MAX_YEAR:
        return None
    for month, days, is_leap in months:
        if offset < days:
            return year, month, offset + 1, is_leap
        offset -= days
    return None


def lunar_label(day: date) -> str:
    """日历上显示的农历短文本：初一显示月份，其余显示日序。"""
    info = solar_to_lunar(day)
    if info is None:
        return ""
    _, month, day_of_month, is_leap = info
    if day_of_month == 1:
        return f"{'闰' if is_leap else ''}{_MONTH_NAMES[month - 1]}"
    return _DAY_NAMES[day_of_month - 1]


def qingming_day(year: int) -> date:
    """清明所在公历日期（1900-2100 通用近似公式）。"""
    century = 4.81 if year >= 2000 else 5.59
    offset = year % 100
    day = int(offset * 0.2422 + century) - int(offset / 4)
    return date(year, 4, day)


def festival_of(day: date) -> str:
    """当天的节日名称，可能为空。"""
    info = solar_to_lunar(day)
    names: list[str] = []
    if info is not None:
        lunar_year, month, day_of_month, is_leap = info
        if not is_leap:
            name = _LUNAR_FESTIVALS.get((month, day_of_month))
            if name:
                names.append(name)
        # 除夕：次日为农历正月初一
        next_info = solar_to_lunar(day + timedelta(days=1))
        if next_info and next_info[1] == 1 and next_info[2] == 1 and not next_info[3]:
            names.append("除夕")
    solar_name = _SOLAR_FESTIVALS.get((day.month, day.day))
    if solar_name:
        names.append(solar_name)
    if day == qingming_day(day.year):
        names.append("清明节")
    return "、".join(dict.fromkeys(names))
