"""Conservative calendar normalization. No processing-clock fallback."""
from __future__ import annotations

import calendar
import re
from datetime import date, timedelta

MONTHS = {name.casefold(): i for i, name in enumerate(calendar.month_name) if name}
TIME_RULES_VERSION = "calendar-v2"


def calendar_value(value: str) -> tuple[str, str] | None:
    value = value.strip()
    patterns = [
        (r"(?<![0-9])([12][0-9]{3})[-年/]([0-9]{1,2})[-月/]([0-9]{1,2})日?(?![0-9])", "ymd"),
        (r"(?<![0-9])([0-9]{1,2}) ([A-Za-z]+),? ([12][0-9]{3})(?![0-9])", "dmy"),
        (r"([A-Za-z]+) ([0-9]{1,2}),? ([12][0-9]{3})(?![0-9])", "mdy"),
    ]
    for pattern, order in patterns:
        m = re.search(pattern, value)
        if m:
            try:
                a, b, c = m.groups()
                day = date(int(a), int(b), int(c)) if order == "ymd" else date(int(c), MONTHS[b.casefold()], int(a)) if order == "dmy" else date(int(c), MONTHS[a.casefold()], int(b))
                return day.isoformat(), "day"
            except (ValueError, KeyError):
                return None
    m = re.fullmatch(r"([12][0-9]{3})[-年/]([0-9]{1,2})月?", value)
    if m:
        y, month = map(int, m.groups())
        if 1 <= month <= 12:
            return f"{y:04d}-{month:02d}", "month"
    m = re.fullmatch(r"([A-Za-z]+) ([12][0-9]{3})", value)
    if m and m[1].casefold() in MONTHS:
        return f"{int(m[2]):04d}-{MONTHS[m[1].casefold()]:02d}", "month"
    if re.fullmatch(r"[12][0-9]{3}年?", value):
        return value.rstrip("年"), "year"
    return None


def normalize_time(expression: str, anchor: str | None = None) -> str:
    direct = calendar_value(expression)
    if direct:
        return f"{expression} [{direct[0]}; precision={direct[1]}]"
    base = calendar_value(anchor) if anchor else None
    relative = expression.casefold().strip()
    days = {"today": 0, "yesterday": -1, "tomorrow": 1, "今天": 0, "昨天": -1, "明天": 1}
    months = {"last month": -1, "next month": 1, "上个月": -1, "上月": -1, "下个月": 1, "下月": 1}
    years = {"last year": -1, "next year": 1, "去年": -1, "明年": 1}
    result = None
    precision = None
    if base:
        y = int(base[0][:4])
        if relative in days and base[1] == "day":
            result = (date.fromisoformat(base[0]) + timedelta(days=days[relative])).isoformat()
            precision = "day"
        elif relative in months and base[1] in {"day", "month"}:
            ordinal = y * 12 + int(base[0][5:7]) - 1 + months[relative]
            yy, mm = divmod(ordinal, 12)
            result = f"{yy:04d}-{mm + 1:02d}"
            precision = "month"
        elif relative in years:
            result = str(y + years[relative])
            precision = "year"
    if result:
        return f"{expression} [{result}; precision={precision}; anchor={base[0] if base else ''}]"
    return expression + (f" [anchor={anchor}]" if anchor else "")
