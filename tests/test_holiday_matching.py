from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest
import requests

from services.holidays import (
    FeriadosApiProvider,
    Holiday,
    HolidayMatch,
    HolidayProvider,
    HolidayService,
    OpenDatasetHolidayProvider,
    ProviderResult,
    get_general_holidays,
    holiday_matches_for_display,
)


class DetachedWeekdayProfile:
    def __init__(self, weekday, display_name, cities):
        self.weekday = weekday
        self.display_name = display_name
        self.cities = cities

    @property
    def label(self):
        raise AssertionError("nÃ£o deve acessar profile.label fora da sessÃ£o")


class FakeProvider(HolidayProvider):
    def get_holidays(self, city, state, year, ibge_code=None):
        if city == "Mateus Leme":
            return ProviderResult(
                (
                    Holiday(
                        date(2026, 8, 24),
                        "Feriado Municipal de Teste",
                        "Municipal",
                        "teste",
                    ),
                ),
                True,
            )
        return ProviderResult((), True)


def test_holiday_in_any_city_marks_the_route() -> None:
    route = SimpleNamespace(
        id=40,
        code="R.40",
        name="Itaúna",
        cities=[
            SimpleNamespace(holiday_city="Itaúna", state="MG", ibge_code="3133808"),
            SimpleNamespace(
                holiday_city="Mateus Leme", state="MG", ibge_code="3140704"
            ),
            SimpleNamespace(holiday_city="Juatuba", state="MG", ibge_code="3136652"),
        ],
    )
    service = HolidayService(
        provider=FakeProvider(), persist=False, general_loader=lambda year, state: []
    )

    matches = service.match_week({date(2026, 8, 21): [route]})

    assert len(matches) == 1
    assert matches[0].route_code == "R.40"
    assert matches[0].city == "Mateus Leme"
    assert matches[0].date == date(2026, 8, 24)
    assert matches[0].loading_date == date(2026, 8, 21)


def test_holiday_matching_uses_cities_from_the_correct_weekday() -> None:
    class WeekdayProvider(HolidayProvider):
        def get_holidays(self, city, state, year, ibge_code=None):
            holidays_by_city = {
                "Mateus Leme": Holiday(
                    date(2026, 8, 18), "Feriado da saída", "Municipal", "teste"
                ),
                "Azurita": Holiday(
                    date(2026, 8, 19), "Feriado da saída", "Municipal", "teste"
                ),
            }
            holiday = holidays_by_city.get(city)
            return ProviderResult((holiday,) if holiday else (), True)

    monday_city = SimpleNamespace(
        holiday_city="Mateus Leme", state="MG", ibge_code="3140704"
    )
    tuesday_city = SimpleNamespace(
        holiday_city="Azurita", state="MG", ibge_code=None
    )
    route = SimpleNamespace(
        id=40,
        code="R.40",
        name="Itaúna",
        cities=[monday_city, tuesday_city],
        weekday_profiles=[
            SimpleNamespace(weekday=0, cities=[monday_city]),
            SimpleNamespace(weekday=1, cities=[tuesday_city]),
        ],
    )
    service = HolidayService(
        provider=WeekdayProvider(),
        persist=False,
        general_loader=lambda year, state: [],
    )

    matches = service.match_week(
        {
            date(2026, 8, 17): [route],
            date(2026, 8, 18): [route],
        }
    )

    assert [(item.date, item.city) for item in matches] == [
        (date(2026, 8, 18), "Mateus Leme"),
        (date(2026, 8, 19), "Azurita"),
    ]


def test_week_city_summary_uses_all_weekday_cities_without_route_day() -> None:
    class WeekCityProvider(HolidayProvider):
        def get_holidays(self, city, state, year, ibge_code=None):
            holidays_by_city = {
                "Azurita": Holiday(
                    date(2026, 8, 19), "Feriado de Azurita", "Municipal", "teste"
                ),
            }
            holiday = holidays_by_city.get(city)
            return ProviderResult((holiday,) if holiday else (), True)

    monday_city = SimpleNamespace(
        holiday_city="Mateus Leme", state="MG", ibge_code="3140704"
    )
    tuesday_city = SimpleNamespace(holiday_city="Azurita", state="MG", ibge_code=None)
    route = SimpleNamespace(
        id=40,
        code="R.40",
        name="ItaÃºna",
        label="ItaÃºna (R.40)",
        cities=[monday_city],
        weekday_profiles=[
            DetachedWeekdayProfile(
                weekday=1,
                display_name="ItaÃºna",
                cities=[tuesday_city],
            ),
        ],
    )
    service = HolidayService(
        provider=WeekCityProvider(),
        persist=False,
        general_loader=lambda year, state: [],
    )

    matches = service.match_week_cities(
        {
            date(2026, 8, 17): [route],
            date(2026, 8, 18): [],
        }
    )

    assert [(item.date, item.city, item.routes) for item in matches] == [
        (date(2026, 8, 19), "Azurita", ("ItaÃºna (R.40)",))
    ]


def test_week_city_summary_deduplicates_same_city_in_the_day() -> None:
    class DuplicateCityProvider(HolidayProvider):
        def get_holidays(self, city, state, year, ibge_code=None):
            return ProviderResult(
                (
                    Holiday(
                        date(2026, 8, 19),
                        "Feriado de Contagem",
                        "Municipal",
                        "teste",
                    ),
                ),
                True,
            )

    city = SimpleNamespace(holiday_city="Contagem", state="MG", ibge_code="3118601")
    routes = [
        SimpleNamespace(
            id=100,
            code="R.100",
            name="Santa Luzia",
            label="Santa Luzia (R.100)",
            cities=[city],
            weekday_profiles=[
                DetachedWeekdayProfile(weekday=1, display_name="Santa Luzia", cities=[city])
            ],
        ),
        SimpleNamespace(
            id=600,
            code="R.600",
            name="Pedro Leopoldo",
            label="Pedro Leopoldo (R.600)",
            cities=[city],
            weekday_profiles=[
                DetachedWeekdayProfile(
                    weekday=1, display_name="Pedro Leopoldo", cities=[city]
                )
            ],
        ),
    ]
    service = HolidayService(
        provider=DuplicateCityProvider(),
        persist=False,
        general_loader=lambda year, state: [],
    )

    matches = service.match_week_cities({date(2026, 8, 18): routes})

    assert len(matches) == 1
    assert matches[0].city == "Contagem"
    assert matches[0].routes == ("Santa Luzia (R.100)", "Pedro Leopoldo (R.600)")


def test_week_city_summary_uses_database_rows_when_persisting(monkeypatch) -> None:
    class RowProvider(OpenDatasetHolidayProvider):
        def get_holidays(self, city, state, year, ibge_code=None):
            return ProviderResult(
                (
                    Holiday(
                        date(2026, 8, 19),
                        "Feriado de Azurita",
                        "Municipal",
                        "teste",
                    ),
                ),
                True,
            )

    def fake_city_rows(route_ids):
        assert route_ids == [40]
        return [
            {
                "route_id": 40,
                "route_code": "R.40",
                "route_name": "ItaÃºna",
                "weekday": 1,
                "display_name": "ItaÃºna",
                "city_original": "AZURITA",
                "municipality_name": "Azurita",
                "state": "MG",
                "ibge_code": "3107009",
            }
        ]

    route = SimpleNamespace(
        id=40,
        code="R.40",
        name="ItaÃºna",
        label="ItaÃºna (R.40)",
        cities=[],
        weekday_profiles=[
            DetachedWeekdayProfile(weekday=1, display_name="ItaÃºna", cities=[])
        ],
    )
    monkeypatch.setattr(
        "services.holidays.database.list_week_holiday_city_rows",
        fake_city_rows,
    )
    monkeypatch.setattr(
        "services.holidays.database.list_manual_holiday_cache", lambda year: []
    )
    service = HolidayService(
        provider=RowProvider(),
        persist=True,
        general_loader=lambda year, state: [],
    )

    matches = service.match_week_cities({date(2026, 8, 18): [route]})

    assert [(item.city, item.routes) for item in matches] == [
        ("Azurita", ("ItaÃºna (R.40)",))
    ]


def test_provider_uses_bearer_authorization(monkeypatch) -> None:
    captured = {}

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"feriados": []}

    def fake_get(url, **kwargs):
        captured.update(kwargs)
        return Response()

    monkeypatch.setattr("services.holidays.requests.get", fake_get)

    result = FeriadosApiProvider("token-valido").get_holidays(
        "Itaúna", "MG", 2026, "3133808"
    )

    assert result.complete
    assert captured["headers"] == {"Authorization": "Bearer token-valido"}


def test_provider_stops_after_rejected_key(monkeypatch) -> None:
    calls = 0

    def fake_get(url, **kwargs):
        nonlocal calls
        calls += 1
        response = requests.Response()
        response.status_code = 401
        response.url = url
        raise requests.HTTPError(response=response)

    monkeypatch.setattr("services.holidays.requests.get", fake_get)
    service = HolidayService(
        provider=FeriadosApiProvider("token-invalido"),
        persist=False,
        general_loader=lambda year, state: [],
    )

    service.city_holidays("Itaúna", "MG", 2026, "3133808")
    service.city_holidays("Mateus Leme", "MG", 2026, "3140704")

    assert calls == 1
    assert service.warnings == {
        "A FERIADOS_API_KEY foi recusada. Copie novamente o token do painel do provedor."
    }


def test_open_dataset_provider_filters_by_ibge_code(monkeypatch) -> None:
    holiday = Holiday(
        date(2026, 8, 21),
        "Feriado Municipal de Teste",
        "Municipal",
        "feriados-brasil",
    )
    monkeypatch.setattr(
        "services.holidays._fetch_open_dataset_year",
        lambda year: {"3140704": (holiday,)},
    )

    result = OpenDatasetHolidayProvider().get_holidays(
        "Mateus Leme", "MG", 2026, "3140704"
    )

    assert result.complete
    assert result.holidays == (holiday,)


def test_open_dataset_provider_loads_each_year_only_once(monkeypatch) -> None:
    calls = 0

    def load_year(year):
        nonlocal calls
        calls += 1
        return {}

    monkeypatch.setattr("services.holidays._fetch_open_dataset_year", load_year)
    provider = OpenDatasetHolidayProvider()

    provider.get_holidays("Itaúna", "MG", 2027, "3133808")
    provider.get_holidays("Mateus Leme", "MG", 2027, "3140704")

    assert calls == 1


def test_open_dataset_is_the_default_provider() -> None:
    service = HolidayService(persist=False)

    assert isinstance(service.provider, OpenDatasetHolidayProvider)


def test_open_dataset_failure_stops_retries_for_other_cities(monkeypatch) -> None:
    calls = 0

    def unavailable_dataset(year):
        nonlocal calls
        calls += 1
        raise requests.Timeout("dataset indisponível")

    monkeypatch.setattr(
        "services.holidays._fetch_open_dataset_year",
        unavailable_dataset,
    )
    monkeypatch.setattr(
        "services.holidays.database.list_manual_holiday_cache", lambda year: []
    )
    monkeypatch.setattr(
        "services.holidays.database.get_cached_city_holidays",
        lambda city_key, year: [],
    )
    service = HolidayService(provider=OpenDatasetHolidayProvider(), persist=True)

    service.city_holidays("Itaúna", "MG", 2027, "3133808")
    service.city_holidays("Mateus Leme", "MG", 2027, "3140704")

    assert calls == 1
    assert service.warnings == {
        "O dataset gratuito está temporariamente indisponível; usando o cache do banco."
    }


def test_open_dataset_does_not_write_each_city_to_database(monkeypatch) -> None:
    holiday = Holiday(
        date(2026, 8, 21),
        "Feriado Municipal de Teste",
        "Municipal",
        "feriados-brasil",
    )
    provider = OpenDatasetHolidayProvider()
    monkeypatch.setattr(
        provider,
        "get_holidays",
        lambda city, state, year, ibge_code=None: ProviderResult(
            (holiday,), complete=True
        ),
    )
    monkeypatch.setattr(
        "services.holidays.database.list_manual_holiday_cache", lambda year: []
    )
    monkeypatch.setattr(
        "services.holidays.database.save_online_city_holidays",
        lambda *args, **kwargs: pytest.fail("não deve gravar o dataset local"),
    )
    service = HolidayService(provider=provider, persist=True)

    result = service.city_holidays("Mateus Leme", "MG", 2026, "3140704")

    assert result == [holiday]


def test_general_holidays_are_loaded_without_network(monkeypatch) -> None:
    get_general_holidays.clear()
    monkeypatch.setattr(
        "services.holidays.requests.get",
        lambda *args, **kwargs: pytest.fail("não deve consultar API externa"),
    )

    result = get_general_holidays(2026, "MG")

    independence = next(item for item in result if item.date == date(2026, 9, 7))
    assert independence.holiday_type == "Nacional"
    assert independence.source == "python-holidays"


def test_national_holiday_is_displayed_only_once_for_all_routes() -> None:
    national = [
        HolidayMatch(
            date=date(2026, 9, 7),
            route_id=route_id,
            route_code=route_code,
            route_name=route_name,
            city="Todas as cidades",
            name="Independência do Brasil",
            holiday_type="Nacional",
            source="python-holidays",
        )
        for route_id, route_code, route_name in (
            (10, "R.10", "Divinópolis"),
            (100, "R.100", "Santa Luzia"),
            (1000, "R.1000", "Cláudio"),
        )
    ]
    municipal = HolidayMatch(
        date=date(2026, 9, 8),
        route_id=40,
        route_code="R.40",
        route_name="Itaúna",
        city="Itaúna",
        name="Feriado Municipal",
        holiday_type="Municipal",
        source="manual",
    )

    result = holiday_matches_for_display([*national, municipal])

    assert len(result) == 2
    assert result[0].city == "Todas as cidades"
    assert result[0].holiday_type == "Nacional"
    assert result[1] == municipal
