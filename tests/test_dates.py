from datetime import date

from utils.dates import (
    business_week,
    month_business_days,
    monday_of,
    route_departure_date,
    route_loading_date,
)


def test_current_week_always_starts_on_monday() -> None:
    assert monday_of(date(2026, 8, 18)) == date(2026, 8, 17)
    assert business_week(date(2026, 8, 18))[-1] == date(2026, 8, 21)


def test_departure_is_the_next_weekday_after_loading() -> None:
    assert route_departure_date(date(2026, 12, 7)) == date(2026, 12, 8)
    assert route_departure_date(date(2026, 12, 11)) == date(2026, 12, 14)


def test_friday_departure_can_cross_the_year_boundary() -> None:
    assert route_departure_date(date(2027, 12, 31)) == date(2028, 1, 3)


def test_loading_is_the_previous_weekday_before_departure() -> None:
    assert route_loading_date(date(2026, 12, 8)) == date(2026, 12, 7)
    assert route_loading_date(date(2026, 12, 14)) == date(2026, 12, 11)


def test_month_business_days_excludes_weekends() -> None:
    days = month_business_days(date(2026, 12, 7))

    assert days[0] == date(2026, 12, 1)
    assert days[-1] == date(2026, 12, 31)
    assert all(day.weekday() < 5 for day in days)
