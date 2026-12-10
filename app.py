from __future__ import annotations

import hashlib
from datetime import date, timedelta

import streamlit as st

from services.database import (
    connection_description,
    ensure_week_schedule,
    initialize_database,
    invalidate_week_holiday_snapshot,
    list_routes,
    load_week_holiday_snapshot,
    load_week_schedule,
    save_week_holiday_snapshot,
)
from services.excel_exporter import export_week_to_excel
from services.excel_importer import sync_canonical_workbook_if_changed
from services.holidays import (
    HolidayService,
    deserialize_week_holiday_results,
    holiday_matches_for_display,
    serialize_week_holiday_results,
)
from ui.auth import is_admin, render_account_sidebar, require_auth
from ui.spreadsheet import (
    LOGO_PATH,
    apply_spreadsheet_style,
    render_city_holiday_summary,
    render_monthly_route_holiday_calendar,
    render_page_header,
    render_png_export_controls,
    render_schedule_table,
)
from utils.dates import (
    MONTH_NAMES,
    month_business_days,
    monday_of,
    route_loading_date,
    today_in_brazil,
    week_title,
)


def _schedule_signature(schedule: dict) -> tuple:
    return tuple(
        (
            day.isoformat(),
            tuple(
                (
                    route.id,
                    route.code,
                    route.name,
                    tuple(
                        (
                            profile.weekday,
                            profile.display_name,
                            tuple(
                                (
                                    city.city_original,
                                    city.municipality_name,
                                    city.state,
                                    city.ibge_code,
                                )
                                for city in profile.cities
                            ),
                        )
                        for profile in getattr(route, "weekday_profiles", ())
                    ),
                    tuple(
                        (
                            city.city_original,
                            city.municipality_name,
                            city.state,
                            city.ibge_code,
                        )
                        for city in route.cities
                    ),
                )
                for route in day_routes
            ),
        )
        for day, day_routes in schedule.items()
    )

st.set_page_config(
    page_title="Escala de Rotas", page_icon=str(LOGO_PATH), layout="wide"
)
role = require_auth()
st.session_state.pop("editing", None)
apply_spreadsheet_style()
render_account_sidebar(role)
render_page_header(
    "Escala semanal de rotas",
    "Planejamento inteligente, feriados integrados e operação em uma única visão.",
    "Logística • Transportes",
)


@st.cache_resource(show_spinner=False)
def bootstrap_application():
    initialize_database()
    return sync_canonical_workbook_if_changed()


try:
    imported = bootstrap_application()
except Exception as error:  # noqa: BLE001 - limite de apresentação da aplicação
    st.error(f"Não foi possível iniciar o banco de dados: {error}")
    st.stop()

if imported and not st.session_state.get("import_notice_seen"):
    st.success("A versão atual de ROTAS_2026.xlsx foi aplicada ao planejamento.")
    st.session_state.import_notice_seen = True

if "week_monday" not in st.session_state:
    st.session_state.week_monday = monday_of(today_in_brazil())
if "week_search_date" not in st.session_state:
    st.session_state.week_search_date = st.session_state.week_monday

with st.container(key="week_navigation"):
    left, center, right = st.columns(3)
    with left:
        if st.button("◀ Anterior", width="stretch"):
            st.session_state.week_monday -= timedelta(days=7)
            st.session_state.week_search_date = st.session_state.week_monday
            st.rerun()
    with center:
        if st.button("Hoje", width="stretch"):
            st.session_state.week_monday = monday_of(today_in_brazil())
            st.session_state.week_search_date = today_in_brazil()
            st.rerun()
    with right:
        if st.button("Próxima ▶", width="stretch"):
            st.session_state.week_monday += timedelta(days=7)
            st.session_state.week_search_date = st.session_state.week_monday
            st.rerun()

with st.form("week_calendar_search"):
    calendar_col, search_col = st.columns([3, 1], vertical_alignment="bottom")
    with calendar_col:
        searched_date = st.date_input(
            "Pesquisar semana por data",
            key="week_search_date",
            format="DD/MM/YYYY",
            help="Escolha qualquer dia; a semana de segunda a sexta será exibida.",
        )
    with search_col:
        search_week = st.form_submit_button(
            "Pesquisar semana", type="primary", width="stretch"
        )

if search_week:
    st.session_state.week_monday = monday_of(searched_date)
    st.rerun()

monday = st.session_state.week_monday
st.subheader(week_title(monday))
st.caption(connection_description())

ensure_week_schedule(monday)
schedule = load_week_schedule(monday)
routes = list_routes(active_only=True)

if not routes:
    st.warning(
        "Nenhuma rota foi importada. Coloque ROTAS_2026.xlsx em data/ e reinicie, "
        "ou envie o arquivo na página Configurações."
    )
    st.stop()

schedule_signature = _schedule_signature(schedule)
schedule_digest = hashlib.sha256(
    repr(("departure-holidays-v1", schedule_signature)).encode("utf-8")
).hexdigest()
holiday_cache_key = (monday.isoformat(), schedule_digest)
refresh_holidays = False
if is_admin(role):
    refresh_holidays = st.button(
        "↻ Atualizar feriados desta semana",
        help="Recalcula e substitui as informações salvas somente para esta semana.",
    )
if refresh_holidays:
    invalidate_week_holiday_snapshot(monday)
    st.session_state.pop("weekly_holiday_results", None)
    st.session_state.pop("monthly_holiday_results", None)

holiday_cache = st.session_state.get("weekly_holiday_results")
holiday_snapshot = (
    None if refresh_holidays else load_week_holiday_snapshot(monday, schedule_digest)
)
if (
    holiday_cache
    and holiday_cache["key"] == holiday_cache_key
    and "city_matches" in holiday_cache
):
    matches = holiday_cache["matches"]
    city_matches = holiday_cache["city_matches"]
    holiday_warnings = holiday_cache["warnings"]
    holiday_source = "session"
elif holiday_snapshot is not None:
    try:
        matches, city_matches, holiday_warnings = deserialize_week_holiday_results(
            holiday_snapshot
        )
        holiday_source = "database"
    except (KeyError, TypeError, ValueError):
        holiday_snapshot = None

if holiday_cache is None or holiday_cache.get("key") != holiday_cache_key:
    if holiday_snapshot is not None:
        st.session_state.weekly_holiday_results = {
            "key": holiday_cache_key,
            "matches": matches,
            "city_matches": city_matches,
            "warnings": holiday_warnings,
        }
    else:
        holiday_source = "calculated"
        with st.spinner("Verificando e salvando os feriados desta semana..."):
            holiday_service = HolidayService()
            matches = holiday_service.match_week(schedule)
            city_matches = holiday_service.match_week_cities(schedule)
            holiday_warnings = set(holiday_service.warnings)
            save_week_holiday_snapshot(
                monday,
                schedule_digest,
                serialize_week_holiday_results(matches, city_matches, holiday_warnings),
            )
        st.session_state.weekly_holiday_results = {
            "key": holiday_cache_key,
            "matches": matches,
            "city_matches": city_matches,
            "warnings": holiday_warnings,
        }

if holiday_source == "database":
    st.caption("Feriados carregados do registro salvo desta semana.")
elif holiday_source == "calculated":
    st.caption("Feriados verificados e salvos para esta semana.")

render_schedule_table(monday, schedule, matches)

calendar_month_options = [
    date(year, month, 1)
    for year in range(monday.year - 2, monday.year + 3)
    for month in range(1, 13)
]
default_calendar_month = monday.replace(day=1)
with st.container(key="monthly_calendar_selector"):
    monthly_reference = st.selectbox(
        "Mês do calendário de feriados",
        options=calendar_month_options,
        index=calendar_month_options.index(default_calendar_month),
        format_func=lambda value: f"{MONTH_NAMES[value.month].title()} de {value.year}",
        help="Escolha o mês que deseja consultar sem alterar a semana exibida acima.",
    )

departure_days = month_business_days(monthly_reference)
loading_days = sorted({route_loading_date(day) for day in departure_days})
monthly_weeks: dict = {}
for loading_day in loading_days:
    week_monday = monday_of(loading_day)
    if week_monday not in monthly_weeks:
        ensure_week_schedule(week_monday)
        monthly_weeks[week_monday] = load_week_schedule(week_monday)
monthly_schedule = {
    loading_day: monthly_weeks[monday_of(loading_day)].get(loading_day, [])
    for loading_day in loading_days
}
monthly_digest = hashlib.sha256(
    repr(("monthly-departure-holidays-v1", _schedule_signature(monthly_schedule))).encode(
        "utf-8"
    )
).hexdigest()
monthly_cache_key = (
    monthly_reference.year,
    monthly_reference.month,
    monthly_digest,
)
monthly_cache = st.session_state.get("monthly_holiday_results")
if monthly_cache and monthly_cache.get("key") == monthly_cache_key:
    monthly_matches = monthly_cache["matches"]
    holiday_warnings.update(monthly_cache.get("warnings", set()))
else:
    with st.spinner("Montando o calendário mensal de feriados nas rotas..."):
        monthly_holiday_service = HolidayService()
        monthly_matches = monthly_holiday_service.match_week(monthly_schedule)
        monthly_warnings = set(monthly_holiday_service.warnings)
    holiday_warnings.update(monthly_warnings)
    st.session_state.monthly_holiday_results = {
        "key": monthly_cache_key,
        "matches": monthly_matches,
        "warnings": monthly_warnings,
    }

render_monthly_route_holiday_calendar(monthly_reference, monthly_matches)
render_png_export_controls(monday, monthly_reference)
render_city_holiday_summary(city_matches)

with st.container(key="schedule_actions"):
    st.caption("Para alterar rotas e cidades, use o planejador visual na tela Rotas.")
    export_bytes = export_week_to_excel(monday, schedule, matches)
    st.download_button(
        "📥 Exportar Excel",
        data=export_bytes,
        file_name=f"escala_{monday:%Y-%m-%d}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        width="stretch",
    )

st.markdown("### Feriados encontrados nas saídas desta escala")
display_matches = holiday_matches_for_display(matches)
if not display_matches:
    st.success("Nenhum feriado encontrado para as rotas desta semana.")
else:
    for match in display_matches:
        if match.holiday_type.casefold() == "nacional":
            title = f"🔴 {match.date:%d/%m/%Y} — Todas as cidades — {match.name}"
        else:
            title = (
                f"🔴 {match.date:%d/%m/%Y} — {match.route_name} "
                f"({match.route_code}) — {match.city}"
            )
        with st.expander(title):
            st.write(f"**Carregamento:** {match.schedule_date:%d/%m/%Y}")
            st.write(f"**Saída:** {match.date:%d/%m/%Y}")
            st.write(f"**Cidade afetada:** {match.city}")
            st.write(f"**Feriado:** {match.name}")
            st.write(f"**Tipo:** {match.holiday_type}")

if holiday_warnings:
    st.info(" ".join(sorted(holiday_warnings)))
