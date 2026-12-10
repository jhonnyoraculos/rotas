from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

WEEKDAY_NAMES = (
    "SEGUNDA-FEIRA",
    "TERÇA-FEIRA",
    "QUARTA-FEIRA",
    "QUINTA-FEIRA",
    "SEXTA-FEIRA",
)

MONTH_NAMES = (
    "",
    "JANEIRO",
    "FEVEREIRO",
    "MARÇO",
    "ABRIL",
    "MAIO",
    "JUNHO",
    "JULHO",
    "AGOSTO",
    "SETEMBRO",
    "OUTUBRO",
    "NOVEMBRO",
    "DEZEMBRO",
)


def today_in_brazil() -> date:
    return datetime.now(ZoneInfo("America/Sao_Paulo")).date()


def monday_of(value: date) -> date:
    return value - timedelta(days=value.weekday())


def business_week(monday: date) -> list[date]:
    start = monday_of(monday)
    return [start + timedelta(days=index) for index in range(5)]


def route_departure_date(loading_date: date) -> date:
    """Retorna a saída no próximo dia útil apó o carregamento."""
    departure = loading_date + timedelta(days=1)
    while departure.weekday() >= 5:
        departure += timedelta(days=1)
    return departure


def route_loading_date(departure_date: date) -> date:
    """Retorna o carregamento no dia útil anterior à saída."""
    loading = departure_date - timedelta(days=1)
    while loading.weekday() >= 5:
        loading -= timedelta(days=1)
    return loading


def month_business_days(reference: date) -> list[date]:
    """Lista os dias de segunda a sexta do mês da data informada."""
    first = reference.replace(day=1)
    if first.month == 12:
        next_month = first.replace(year=first.year + 1, month=1)
    else:
        next_month = first.replace(month=first.month + 1)
    days: list[date] = []
    current = first
    while current < next_month:
        if current.weekday() < 5:
            days.append(current)
        current += timedelta(days=1)
    return days


def week_title(monday: date) -> str:
    days = business_week(monday)
    return f"Semana de {days[0]:%d/%m/%Y} até {days[-1]:%d/%m/%Y}"
