"""GB electricity settlement calendar.

A GB settlement day runs from 00:00 to 24:00 *Europe/London local time* and is
divided into 30-minute settlement periods numbered from 1. Because of British
Summer Time a settlement day has 46 periods on the spring clock change (last
Sunday of March), 50 on the autumn change (last Sunday of October) and 48
otherwise. Period starts are derived here from the official time zone rules,
so source-supplied UTC start times can be cross-checked rather than trusted
blindly.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

LONDON = ZoneInfo("Europe/London")
PERIOD = timedelta(minutes=30)


def _local_midnight_utc(day: date) -> datetime:
    # GB clocks change at 01:00 UTC, so local midnight is never ambiguous.
    return datetime.combine(day, time(0), tzinfo=LONDON).astimezone(timezone.utc)


def periods_in_day(day: date) -> int:
    span = _local_midnight_utc(day + timedelta(days=1)) - _local_midnight_utc(day)
    return int(span / PERIOD)


def period_start_utc(day: date, period: int) -> datetime:
    if not 1 <= period <= periods_in_day(day):
        raise ValueError(f"Settlement period {period} does not exist on {day} "
                         f"({periods_in_day(day)} periods)")
    return _local_midnight_utc(day) + (period - 1) * PERIOD


def settlement_period_of(instant: datetime) -> tuple[date, int]:
    """Map an aware instant to ``(settlement_date, settlement_period)``."""
    if instant.tzinfo is None:
        raise ValueError("Naive datetimes are ambiguous; supply an aware datetime")
    day = instant.astimezone(LONDON).date()
    return day, int((instant - _local_midnight_utc(day)) / PERIOD) + 1


def date_range(start: date, end: date) -> list[date]:
    if end < start:
        raise ValueError("end must not be before start")
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]
