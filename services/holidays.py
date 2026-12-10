from __future__ import annotations

import json
import os
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import holidays as python_holidays
import requests
import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError

from services import database
from utils.city_normalizer import normalize_text
from utils.dates import route_departure_date


@dataclass(frozen=True)
class Holiday:
    date: date
    name: str
    holiday_type: str
    source: str


@dataclass(frozen=True)
class ProviderResult:
    holidays: tuple[Holiday, ...]
    complete: bool
    message: str | None = None
    stop_requests: bool = False


@dataclass(frozen=True)
class HolidayMatch:
    date: date
    route_id: int
    route_code: str
    route_name: str
    city: str
    name: str
    holiday_type: str
    source: str
    loading_date: date | None = None

    @property
    def schedule_date(self) -> date:
        return self.loading_date or self.date


@dataclass(frozen=True)
class CityHolidayMatch:
    date: date
    city: str
    state: str
    name: str
    holiday_type: str
    source: str
    routes: tuple[str, ...] = ()
    loading_date: date | None = None


def serialize_week_holiday_results(
    matches: Iterable[HolidayMatch],
    city_matches: Iterable[CityHolidayMatch],
    warnings: Iterable[str],
) -> dict:
    """Converte o resultado semanal para o formato JSON persistido no banco."""
    return {
        "matches": [
            {
                "date": item.date.isoformat(),
                "route_id": item.route_id,
                "route_code": item.route_code,
                "route_name": item.route_name,
                "city": item.city,
                "name": item.name,
                "holiday_type": item.holiday_type,
                "source": item.source,
                "loading_date": (
                    item.loading_date.isoformat() if item.loading_date else None
                ),
            }
            for item in matches
        ],
        "city_matches": [
            {
                "date": item.date.isoformat(),
                "city": item.city,
                "state": item.state,
                "name": item.name,
                "holiday_type": item.holiday_type,
                "source": item.source,
                "routes": list(item.routes),
                "loading_date": (
                    item.loading_date.isoformat() if item.loading_date else None
                ),
            }
            for item in city_matches
        ],
        "warnings": sorted(set(warnings)),
    }


def deserialize_week_holiday_results(
    payload: dict,
) -> tuple[list[HolidayMatch], list[CityHolidayMatch], set[str]]:
    """Restaura as estruturas usadas pela interface a partir do snapshot semanal."""
    matches = [
        HolidayMatch(
            date=date.fromisoformat(item["date"]),
            route_id=int(item["route_id"]),
            route_code=str(item["route_code"]),
            route_name=str(item["route_name"]),
            city=str(item["city"]),
            name=str(item["name"]),
            holiday_type=str(item["holiday_type"]),
            source=str(item["source"]),
            loading_date=(
                date.fromisoformat(item["loading_date"])
                if item.get("loading_date")
                else None
            ),
        )
        for item in payload.get("matches", [])
    ]
    city_matches = [
        CityHolidayMatch(
            date=date.fromisoformat(item["date"]),
            city=str(item["city"]),
            state=str(item["state"]),
            name=str(item["name"]),
            holiday_type=str(item["holiday_type"]),
            source=str(item["source"]),
            routes=tuple(str(route) for route in item.get("routes", [])),
            loading_date=(
                date.fromisoformat(item["loading_date"])
                if item.get("loading_date")
                else None
            ),
        )
        for item in payload.get("city_matches", [])
    ]
    return matches, city_matches, set(payload.get("warnings", []))


def holiday_matches_for_display(
    matches: Iterable[HolidayMatch],
) -> list[HolidayMatch]:
    """Remove repetições por rota dos feriados que atingem todo o país."""
    result: list[HolidayMatch] = []
    national_seen: set[tuple[date, str, str]] = set()
    for match in matches:
        if normalize_text(match.holiday_type) == "NACIONAL":
            key = (
                match.date,
                normalize_text(match.name),
                normalize_text(match.holiday_type),
            )
            if key in national_seen:
                continue
            national_seen.add(key)
        result.append(match)
    return result


class HolidayProvider(ABC):
    @abstractmethod
    def get_holidays(
        self, city: str, state: str, year: int, ibge_code: str | None = None
    ) -> ProviderResult:
        raise NotImplementedError


def _parse_date(value: str) -> date:
    text = value.strip()
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        try:
            day, month, year = (int(part) for part in text[:10].split("/"))
            return date(year, month, day)
        except (ValueError, TypeError):
            raise ValueError(f"Data de feriado inválida: {value}") from None


def _api_key() -> str | None:
    value = os.getenv("FERIADOS_API_KEY")
    if value:
        return value
    try:
        secret = st.secrets.get("FERIADOS_API_KEY")
        return str(secret) if secret else None
    except (KeyError, FileNotFoundError, TypeError, StreamlitSecretNotFoundError):
        return None


class FeriadosApiProvider(HolidayProvider):
    """Provedor municipal substituível, consultado por código IBGE."""

    base_url = "https://feriadosapi.com/api/v1/feriados/cidade/{ibge_code}"

    def __init__(self, api_key: str | None = None, timeout: int = 12):
        raw_key = api_key or _api_key()
        if raw_key and raw_key.lower().startswith("bearer "):
            raw_key = raw_key[7:]
        self.api_key = raw_key.strip() if raw_key else None
        self.timeout = timeout

    def get_holidays(
        self, city: str, state: str, year: int, ibge_code: str | None = None
    ) -> ProviderResult:
        if not ibge_code:
            return ProviderResult((), False, "Município sem código IBGE.")
        if not self.api_key:
            return ProviderResult(
                (),
                False,
                "FERIADOS_API_KEY não configurada; cobertura municipal parcial.",
                stop_requests=True,
            )
        try:
            response = requests.get(
                self.base_url.format(ibge_code=ibge_code),
                params={"ano": year},
                headers={"Authorization": f"Bearer {self.api_key}"},
                timeout=self.timeout,
            )
            response.raise_for_status()
            payload = response.json()
            items = (
                payload.get("feriados", payload)
                if isinstance(payload, dict)
                else payload
            )
            parsed = []
            for item in items:
                parsed.append(
                    Holiday(
                        date=_parse_date(str(item["data"])),
                        name=str(item["nome"]),
                        holiday_type=str(item.get("tipo", "Municipal")).title(),
                        source="feriadosapi",
                    )
                )
            return ProviderResult(tuple(parsed), True)
        except requests.HTTPError as error:
            status = error.response.status_code if error.response is not None else None
            messages = {
                401: "A FERIADOS_API_KEY foi recusada. Copie novamente o token do painel do provedor.",
                403: "A chave não possui acesso aos municípios do interior ou está sem cota.",
                429: "O limite de consultas da Feriados API foi atingido. Tente novamente mais tarde.",
            }
            message = messages.get(
                status,
                f"A Feriados API respondeu com erro HTTP {status or 'desconhecido'}.",
            )
            return ProviderResult((), False, message, stop_requests=True)
        except requests.RequestException:
            return ProviderResult(
                (),
                False,
                "A Feriados API está indisponível. Os dados em cache continuam em uso.",
                stop_requests=True,
            )
        except (ValueError, TypeError, KeyError):
            return ProviderResult(
                (),
                False,
                "A Feriados API retornou uma resposta inválida. Os dados em cache continuam em uso.",
                stop_requests=True,
            )


OPEN_DATASET_URL = (
    "https://raw.githubusercontent.com/joaopbini/feriados-brasil/"
    "master/dados/feriados/municipal/json/{year}.json"
)
OPEN_DATASET_LOCAL = Path(__file__).resolve().parents[1] / "data" / "holidays"


@st.cache_data(ttl=604800, show_spinner=False)
def _fetch_open_dataset_year(year: int) -> dict[str, tuple[Holiday, ...]]:
    local_file = OPEN_DATASET_LOCAL / f"municipal_{year}.json"
    if local_file.exists():
        payload = json.loads(local_file.read_text(encoding="utf-8"))
    else:
        response = requests.get(OPEN_DATASET_URL.format(year=year), timeout=8)
        response.raise_for_status()
        payload = response.json()
    if not isinstance(payload, list):
        raise TypeError("Formato inesperado no dataset de feriados municipais.")

    grouped: dict[str, list[Holiday]] = {}
    seen: set[tuple[str, date, str, str]] = set()
    for item in payload:
        ibge_code = str(item.get("codigo_ibge") or "").strip()
        if not ibge_code:
            continue
        holiday = Holiday(
            date=_parse_date(str(item["data"])),
            name=str(item.get("nome") or "Feriado Municipal"),
            holiday_type=str(item.get("tipo") or "Municipal").title(),
            source="feriados-brasil",
        )
        key = (ibge_code, holiday.date, holiday.name, holiday.holiday_type)
        if key in seen:
            continue
        seen.add(key)
        grouped.setdefault(ibge_code, []).append(holiday)
    return {
        code: tuple(sorted(entries, key=lambda holiday: holiday.date))
        for code, entries in grouped.items()
    }


class OpenDatasetHolidayProvider(HolidayProvider):
    """Dataset aberto por ano, sem conta ou token, indexado por código IBGE."""

    def __init__(self) -> None:
        self._holidays_by_year: dict[int, dict[str, tuple[Holiday, ...]]] = {}

    def get_holidays(
        self, city: str, state: str, year: int, ibge_code: str | None = None
    ) -> ProviderResult:
        if not ibge_code:
            return ProviderResult((), False, "Município sem código IBGE.")
        try:
            if year not in self._holidays_by_year:
                self._holidays_by_year[year] = _fetch_open_dataset_year(year)
            holidays_by_city = self._holidays_by_year[year]
            return ProviderResult(
                holidays_by_city.get(str(ibge_code), ()),
                complete=True,
            )
        except requests.HTTPError as error:
            status = error.response.status_code if error.response is not None else None
            if status == 404:
                message = (
                    f"O dataset gratuito ainda não possui dados municipais de {year}."
                )
            else:
                message = "Não foi possível baixar o dataset gratuito de feriados."
            return ProviderResult((), False, message, stop_requests=True)
        except requests.RequestException:
            return ProviderResult(
                (),
                False,
                "O dataset gratuito está temporariamente indisponível; usando o cache do banco.",
                stop_requests=True,
            )
        except (ValueError, TypeError, KeyError):
            return ProviderResult(
                (),
                False,
                "O dataset gratuito retornou dados inválidos; usando o cache do banco.",
                stop_requests=True,
            )


@st.cache_data(ttl=86400, show_spinner=False)
def get_general_holidays(year: int, state: str = "MG") -> tuple[Holiday, ...]:
    """Calendário nacional e estadual local, sem espera por serviços externos."""
    national: dict[date, Holiday] = {}
    offline_national = python_holidays.country_holidays("BR", years=[year])
    for holiday_date, name in offline_national.items():
        national[holiday_date] = Holiday(
            holiday_date, str(name), "Nacional", "python-holidays"
        )

    result = dict(national)
    try:
        state_calendar = python_holidays.country_holidays(
            "BR", subdiv=state.upper(), years=[year]
        )
        for holiday_date, name in state_calendar.items():
            if holiday_date not in national:
                result[holiday_date] = Holiday(
                    holiday_date, str(name), "Estadual", "python-holidays"
                )
    except (NotImplementedError, ValueError):
        pass
    return tuple(sorted(result.values(), key=lambda item: item.date))


@st.cache_data(ttl=86400, show_spinner=False)
def _fetch_city_online(
    city: str,
    state: str,
    year: int,
    ibge_code: str | None,
    _api_key_value: str | None,
) -> ProviderResult:
    return FeriadosApiProvider(_api_key_value).get_holidays(
        city, state, year, ibge_code
    )


def clear_holiday_memory_cache() -> None:
    get_general_holidays.clear()
    _fetch_city_online.clear()
    _fetch_open_dataset_year.clear()


class HolidayService:
    def __init__(
        self,
        provider: HolidayProvider | None = None,
        persist: bool = True,
        general_loader: Callable[[int, str], Iterable[Holiday]] = get_general_holidays,
    ):
        self.provider = provider or OpenDatasetHolidayProvider()
        self.persist = persist
        self.general_loader = general_loader
        self.warnings: set[str] = set()
        self._municipal_requests_blocked = False
        self._manual_by_year: dict[int, dict[str, list[Holiday]]] = {}
        self._city_holidays_cache: dict[
            tuple[str, str, int, str | None], tuple[Holiday, ...]
        ] = {}

    def _city_key(self, city: str, ibge_code: str | None) -> str:
        return str(ibge_code) if ibge_code else normalize_text(city)

    def city_holidays(
        self, city: str, state: str, year: int, ibge_code: str | None
    ) -> list[Holiday]:
        cache_key = (normalize_text(city), state.upper(), year, ibge_code)
        if cache_key not in self._city_holidays_cache:
            self._city_holidays_cache[cache_key] = tuple(
                self._load_city_holidays(city, state, year, ibge_code)
            )
        return list(self._city_holidays_cache[cache_key])

    def _load_city_holidays(
        self, city: str, state: str, year: int, ibge_code: str | None
    ) -> list[Holiday]:
        city_key = self._city_key(city, ibge_code)
        if not self.persist:
            if self._municipal_requests_blocked:
                return []
            response = self.provider.get_holidays(city, state, year, ibge_code)
            if response.message:
                self.warnings.add(response.message)
            if response.stop_requests:
                self._municipal_requests_blocked = True
            return list(response.holidays)

        if isinstance(self.provider, OpenDatasetHolidayProvider):
            if self._municipal_requests_blocked:
                return self._manual_holidays(city_key, year)
            response = self.provider.get_holidays(city, state, year, ibge_code)
            if response.message:
                self.warnings.add(response.message)
            if response.stop_requests:
                self._municipal_requests_blocked = True
            if response.complete:
                combined = {
                    (item.date, item.name, item.holiday_type): item
                    for item in response.holidays
                }
                for item in self._manual_holidays(city_key, year):
                    combined[(item.date, item.name, item.holiday_type)] = item
                return sorted(combined.values(), key=lambda item: item.date)
            if not ibge_code:
                return self._manual_holidays(city_key, year)

        cached = database.get_cached_city_holidays(city_key, year)
        if self._municipal_requests_blocked:
            return [
                Holiday(item.date, item.holiday_name, item.holiday_type, item.source)
                for item in cached
            ]
        if database.holiday_sync_is_fresh(city_key, year):
            return [
                Holiday(item.date, item.holiday_name, item.holiday_type, item.source)
                for item in cached
            ]

        if isinstance(self.provider, FeriadosApiProvider):
            response = _fetch_city_online(
                city, state, year, ibge_code, self.provider.api_key
            )
        else:
            response = self.provider.get_holidays(city, state, year, ibge_code)
        if response.complete:
            database.save_online_city_holidays(
                city_key,
                city,
                state,
                ibge_code,
                year,
                [
                    {
                        "date": item.date,
                        "name": item.name,
                        "type": item.holiday_type,
                        "source": item.source,
                    }
                    for item in response.holidays
                ],
                complete=True,
            )
            cached = database.get_cached_city_holidays(city_key, year)
        elif response.message:
            self.warnings.add(response.message)
        if response.stop_requests:
            self._municipal_requests_blocked = True

        return [
            Holiday(item.date, item.holiday_name, item.holiday_type, item.source)
            for item in cached
        ]

    def _manual_holidays(self, city_key: str, year: int) -> list[Holiday]:
        if year not in self._manual_by_year:
            grouped: dict[str, list[Holiday]] = {}
            for item in database.list_manual_holiday_cache(year):
                grouped.setdefault(item.city_key, []).append(
                    Holiday(
                        item.date,
                        item.holiday_name,
                        item.holiday_type,
                        item.source,
                    )
                )
            self._manual_by_year[year] = grouped
        return self._manual_by_year[year].get(city_key, [])

    def match_week(self, schedule: dict[date, list]) -> list[HolidayMatch]:
        matches: list[HolidayMatch] = []
        seen: set[tuple] = set()
        general_by_year_state: dict[tuple[int, str], list[Holiday]] = {}

        for loading_day, routes in schedule.items():
            departure_day = route_departure_date(loading_day)
            state = "MG"
            key = (departure_day.year, state)
            if key not in general_by_year_state:
                general_by_year_state[key] = list(
                    self.general_loader(departure_day.year, state)
                )
            general_today = [
                item
                for item in general_by_year_state[key]
                if item.date == departure_day
            ]
            for route in routes:
                for item in general_today:
                    city_label = (
                        "Todas as cidades"
                        if normalize_text(item.holiday_type) == "NACIONAL"
                        else "Minas Gerais"
                    )
                    self._append_match(
                        matches,
                        seen,
                        loading_day,
                        departure_day,
                        route,
                        city_label,
                        item,
                    )

                weekday_profile = next(
                    (
                        profile
                        for profile in getattr(route, "weekday_profiles", ())
                        if profile.weekday == loading_day.weekday()
                    ),
                    None,
                )
                route_cities = (
                    weekday_profile.cities
                    if weekday_profile is not None
                    else route.cities
                )
                for route_city in route_cities:
                    city = route_city.holiday_city
                    for item in self.city_holidays(
                        city,
                        route_city.state,
                        departure_day.year,
                        route_city.ibge_code,
                    ):
                        if item.date != departure_day:
                            continue
                        if normalize_text(item.holiday_type) in {
                            "NACIONAL",
                            "ESTADUAL",
                        }:
                            continue
                        self._append_match(
                            matches,
                            seen,
                            loading_day,
                            departure_day,
                            route,
                            city,
                            item,
                        )
        return sorted(
            matches,
            key=lambda item: (
                item.schedule_date,
                item.route_code,
                item.city,
                item.name,
            ),
        )

    def match_week_cities(self, schedule: dict[date, list]) -> list[CityHolidayMatch]:
        matches: list[CityHolidayMatch] = []
        seen: set[tuple] = set()
        general_by_year_state: dict[tuple[int, str], list[Holiday]] = {}
        routes = self._routes_in_week(schedule)
        route_ids = [route.id for route in routes]
        weekday_city_rows = (
            database.list_week_holiday_city_rows(route_ids)
            if self.persist and route_ids
            else []
        )

        for loading_day in sorted(schedule):
            departure_day = route_departure_date(loading_day)
            state = "MG"
            key = (departure_day.year, state)
            if key not in general_by_year_state:
                general_by_year_state[key] = list(
                    self.general_loader(departure_day.year, state)
                )
            for item in general_by_year_state[key]:
                if item.date != departure_day:
                    continue
                city_label = (
                    "Todas as cidades"
                    if normalize_text(item.holiday_type) == "NACIONAL"
                    else "Minas Gerais"
                )
                self._append_city_match(
                    matches,
                    seen,
                    loading_day,
                    departure_day,
                    city_label,
                    state,
                    item,
                    (),
                )

            weekday_cities = (
                self._weekday_cities_from_rows(
                    weekday_city_rows, loading_day.weekday()
                )
                if weekday_city_rows
                else self._weekday_cities(routes, loading_day.weekday())
            )
            for city, city_state, ibge_code, route_labels in weekday_cities:
                for item in self.city_holidays(
                    city, city_state, departure_day.year, ibge_code
                ):
                    if item.date != departure_day:
                        continue
                    if normalize_text(item.holiday_type) in {
                        "NACIONAL",
                        "ESTADUAL",
                    }:
                        continue
                    self._append_city_match(
                        matches,
                        seen,
                        loading_day,
                        departure_day,
                        city,
                        city_state,
                        item,
                        route_labels,
                    )

        return sorted(
            matches,
            key=lambda item: (
                item.date,
                normalize_text(item.city),
                normalize_text(item.name),
            ),
        )

    @staticmethod
    def _routes_in_week(schedule: dict[date, list]) -> list:
        routes_by_id = {}
        for routes in schedule.values():
            for route in routes:
                routes_by_id.setdefault(route.id, route)
        return list(routes_by_id.values())

    @staticmethod
    def _weekday_cities(
        routes: list, weekday: int
    ) -> list[tuple[str, str, str | None, tuple[str, ...]]]:
        grouped: dict[tuple[str, str], dict] = {}
        for route in routes:
            weekday_profile = next(
                (
                    profile
                    for profile in getattr(route, "weekday_profiles", ())
                    if profile.weekday == weekday
                ),
                None,
            )
            route_cities = (
                weekday_profile.cities if weekday_profile is not None else route.cities
            )
            fallback_label = getattr(
                route,
                "label",
                f"{getattr(route, 'name', '')} ({getattr(route, 'code', '')})",
            )
            if weekday_profile is not None:
                display_name = getattr(weekday_profile, "display_name", None)
                route_code = getattr(route, "code", "")
                route_label = (
                    f"{display_name} ({route_code})"
                    if display_name and route_code
                    else fallback_label
                )
            else:
                route_label = fallback_label
            for route_city in route_cities:
                city = route_city.holiday_city
                state = route_city.state
                ibge_code = route_city.ibge_code
                key = (str(ibge_code) if ibge_code else normalize_text(city), state)
                entry = grouped.setdefault(
                    key,
                    {
                        "city": city,
                        "state": state,
                        "ibge_code": ibge_code,
                        "routes": [],
                    },
                )
                if route_label not in entry["routes"]:
                    entry["routes"].append(route_label)

        return [
            (
                entry["city"],
                entry["state"],
                entry["ibge_code"],
                tuple(entry["routes"]),
            )
            for entry in grouped.values()
        ]

    @staticmethod
    def _weekday_cities_from_rows(
        rows: list[dict], weekday: int
    ) -> list[tuple[str, str, str | None, tuple[str, ...]]]:
        route_has_weekday_profile = {
            row["route_id"] for row in rows if row.get("weekday") == weekday
        }
        grouped: dict[tuple[str, str], dict] = {}
        for row in rows:
            row_weekday = row.get("weekday")
            if row_weekday is None:
                if row["route_id"] in route_has_weekday_profile:
                    continue
            elif row_weekday != weekday:
                continue

            city = row.get("municipality_name") or row["city_original"]
            state = row.get("state") or "MG"
            ibge_code = row.get("ibge_code")
            route_label = f"{row['display_name']} ({row['route_code']})"
            key = (str(ibge_code) if ibge_code else normalize_text(city), state)
            entry = grouped.setdefault(
                key,
                {
                    "city": city,
                    "state": state,
                    "ibge_code": ibge_code,
                    "routes": [],
                },
            )
            if route_label not in entry["routes"]:
                entry["routes"].append(route_label)

        return [
            (
                entry["city"],
                entry["state"],
                entry["ibge_code"],
                tuple(entry["routes"]),
            )
            for entry in grouped.values()
        ]

    @staticmethod
    def _append_match(
        matches: list[HolidayMatch],
        seen: set[tuple],
        loading_day: date,
        departure_day: date,
        route,
        city: str,
        holiday: Holiday,
    ) -> None:
        key = (
            loading_day,
            departure_day,
            route.id,
            normalize_text(city),
            holiday.name,
            holiday.holiday_type,
        )
        if key in seen:
            return
        seen.add(key)
        matches.append(
            HolidayMatch(
                date=departure_day,
                route_id=route.id,
                route_code=route.code,
                route_name=route.name,
                city=city,
                name=holiday.name,
                holiday_type=holiday.holiday_type,
                source=holiday.source,
                loading_date=loading_day,
            )
        )

    @staticmethod
    def _append_city_match(
        matches: list[CityHolidayMatch],
        seen: set[tuple],
        loading_day: date,
        departure_day: date,
        city: str,
        state: str,
        holiday: Holiday,
        routes: tuple[str, ...],
    ) -> None:
        key = (
            loading_day,
            departure_day,
            normalize_text(city),
            state,
            normalize_text(holiday.name),
            normalize_text(holiday.holiday_type),
        )
        if key in seen:
            return
        seen.add(key)
        matches.append(
            CityHolidayMatch(
                date=departure_day,
                city=city,
                state=state,
                name=holiday.name,
                holiday_type=holiday.holiday_type,
                source=holiday.source,
                routes=routes,
                loading_date=loading_day,
            )
        )
