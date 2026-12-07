"""Deterministic date arithmetic. Leave day counts come from here, never from the LLM."""
from collections.abc import Iterable
from datetime import date, timedelta


def working_days(start: date, end: date, holidays: Iterable[date] = ()) -> list[date]:
    """Return each working day in [start, end], skipping Sat/Sun and company holidays."""
    if end < start:
        return []
    hols = set(holidays)
    days: list[date] = []
    cur = start
    while cur <= end:
        if cur.weekday() < 5 and cur not in hols:
            days.append(cur)
        cur += timedelta(days=1)
    return days


def add_working_days(start: date, n: int, holidays: Iterable[date] = ()) -> date:
    """Return the date of the n-th working day counting `start` as day 1 (if it is a working day)."""
    if n < 1:
        raise ValueError("n must be >= 1")
    hols = set(holidays)
    cur = start
    count = 0
    while True:
        if cur.weekday() < 5 and cur not in hols:
            count += 1
            if count == n:
                return cur
        cur += timedelta(days=1)


def today_local() -> date:
    """Today's date in the company time zone (APP_TIMEZONE, default Asia/Kolkata)."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from app.config import get_settings

    return datetime.now(ZoneInfo(get_settings().app_timezone)).date()


def fmt_date(d: date) -> str:
    """'Thu, 10 Dec 2026'"""
    return d.strftime("%a, %d %b %Y").replace(" 0", " ")
