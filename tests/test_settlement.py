from datetime import date, datetime, timedelta, timezone

import pytest

from gbgrid.settlement import date_range, period_start_utc, periods_in_day, settlement_period_of

UTC = timezone.utc


@pytest.mark.parametrize("day, n", [
    ("2025-03-30", 46), ("2025-10-26", 50), ("2026-03-29", 46), ("2026-10-25", 50),
    ("2026-06-01", 48), ("2026-01-15", 48), ("2026-10-24", 48), ("2026-10-26", 48),
])
def test_periods_in_day_handles_clock_changes(day, n):
    assert periods_in_day(date.fromisoformat(day)) == n


def test_autumn_clock_change_period_starts():
    d = date(2026, 10, 25)
    assert period_start_utc(d, 1) == datetime(2026, 10, 24, 23, 0, tzinfo=UTC)
    assert period_start_utc(d, 4) == datetime(2026, 10, 25, 0, 30, tzinfo=UTC)
    # 01:00-02:00 local happens twice: periods 3-6 are four consecutive UTC half hours
    assert period_start_utc(d, 50) == datetime(2026, 10, 25, 23, 30, tzinfo=UTC)


def test_spring_clock_change_period_starts():
    d = date(2026, 3, 29)
    assert period_start_utc(d, 1) == datetime(2026, 3, 29, 0, 0, tzinfo=UTC)
    assert period_start_utc(d, 46) == datetime(2026, 3, 29, 22, 30, tzinfo=UTC)


def test_nonexistent_period_rejected():
    with pytest.raises(ValueError):
        period_start_utc(date(2026, 11, 17), 49)
    with pytest.raises(ValueError):
        period_start_utc(date(2026, 3, 29), 47)


def test_round_trip_and_contiguity_2024_2027():
    previous = None
    for d in date_range(date(2024, 1, 1), date(2027, 12, 31)):
        for p in range(1, periods_in_day(d) + 1):
            start = period_start_utc(d, p)
            assert settlement_period_of(start) == (d, p)
            if previous is not None:
                assert start - previous == timedelta(minutes=30)
            previous = start


def test_naive_datetime_rejected():
    with pytest.raises(ValueError):
        settlement_period_of(datetime(2026, 10, 25, 1, 30))
