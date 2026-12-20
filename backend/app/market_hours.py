"""NSE/BSE cash-session helpers for live vs last-session EOD data."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))


def now_ist(now: datetime | None = None) -> datetime:
    current = now or datetime.now(IST)
    if current.tzinfo is None:
        return current.replace(tzinfo=IST)
    return current.astimezone(IST)


def is_cash_market_open(now: datetime | None = None) -> bool:
    current = now_ist(now)
    if current.weekday() >= 5:
        return False
    minutes = current.hour * 60 + current.minute
    return (9 * 60 + 15) <= minutes < (15 * 60 + 30)


def session_date_label(now: datetime | None = None) -> str:
    current = now_ist(now)
    day = current.date() if is_cash_market_open(current) else last_completed_session_date(current)
    return f"{day.day} {day.strftime('%b')}"


def last_completed_session_date(now: datetime | None = None):
    current = now_ist(now)
    day = current.date()
    minutes = current.hour * 60 + current.minute
    if current.weekday() < 5 and minutes >= (15 * 60 + 30):
        return day
    day = day - timedelta(days=1)
    while day.weekday() >= 5:
        day = day - timedelta(days=1)
    return day
