from datetime import date

from utils.dates import business_week, monday_of, route_departure_date


def test_current_week_always_starts_on_monday() -> None:
    assert monday_of(date(2026, 8, 18)) == date(2026, 8, 17)
    assert business_week(date(2026, 8, 18))[-1] == date(2026, 8, 21)


def test_departure_is_the_next_weekday_after_loading() -> None:
    assert route_departure_date(date(2026, 12, 7)) == date(2026, 12, 8)
    assert route_departure_date(date(2026, 12, 11)) == date(2026, 12, 14)


def test_friday_departure_can_cross_the_year_boundary() -> None:
    assert route_departure_date(date(2027, 12, 31)) == date(2028, 1, 3)
