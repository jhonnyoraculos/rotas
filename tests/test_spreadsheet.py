from __future__ import annotations

from datetime import date
from types import SimpleNamespace

from ui.spreadsheet import (
    render_city_holiday_summary,
    render_holiday_cards,
    render_monthly_route_holiday_calendar,
    render_png_export_controls,
    render_schedule_table,
)


def test_alert_cell_expands_its_holiday_details_inline(monkeypatch) -> None:
    loading_day = date(2026, 8, 19)
    departure_day = date(2026, 8, 20)
    route = SimpleNamespace(id=900, label="BOM DESPACHO (R.900)")
    match = SimpleNamespace(
        date=departure_day,
        loading_date=loading_day,
        route_id=900,
        city="Bom Despacho",
        name="Assunção de Nossa Senhora",
        holiday_type="Municipal",
    )
    rendered: list[str] = []
    monkeypatch.setattr(
        "ui.spreadsheet.st.markdown",
        lambda content, **kwargs: rendered.append(content),
    )

    render_schedule_table(loading_day, {loading_day: [route]}, [match])

    assert len(rendered) == 1
    assert '<details class="holiday-cell">' in rendered[0]
    assert 'id="weekly-route-export"' in rendered[0]
    assert "<summary>" in rendered[0]
    assert "BOM DESPACHO (R.900)" in rendered[0]
    assert "Bom Despacho" in rendered[0]
    assert "Assunção de Nossa Senhora" in rendered[0]
    assert "Municipal" in rendered[0]
    assert "Carregamento:</strong> 19/08/2026" in rendered[0]
    assert "Saída:</strong> 20/08/2026" in rendered[0]
    assert "holiday_date=" not in rendered[0]
    assert '<div class="route-week-mobile">' in rendered[0]
    assert '<section class="route-day-card alert">' in rendered[0]
    assert '<details class="route-mobile-item">' in rendered[0]


def test_holiday_cards_render_a_safe_mobile_version(monkeypatch) -> None:
    entry = SimpleNamespace(
        date=date(2026, 8, 19),
        city="Bom Despacho",
        state="MG",
        holiday_name="Feriado <Municipal>",
        holiday_type="Municipal",
        source="manual",
    )
    rendered: list[str] = []
    monkeypatch.setattr(
        "ui.spreadsheet.st.markdown",
        lambda content, **kwargs: rendered.append(content),
    )

    render_holiday_cards([entry])

    assert len(rendered) == 1
    assert '<div class="holiday-mobile-list">' in rendered[0]
    assert "19/08/2026" in rendered[0]
    assert "Bom Despacho" in rendered[0]
    assert "Feriado &lt;Municipal&gt;" in rendered[0]
    assert "Feriado <Municipal>" not in rendered[0]


def test_city_holiday_summary_renders_week_cities(monkeypatch) -> None:
    entry = SimpleNamespace(
        date=date(2026, 8, 19),
        city="Bom <Despacho>",
        state="MG",
        name="AssunÃ§Ã£o de Nossa Senhora",
        holiday_type="Municipal",
        routes=("Bom Despacho (R.900)",),
    )
    rendered: list[str] = []
    monkeypatch.setattr(
        "ui.spreadsheet.st.markdown",
        lambda content, **kwargs: rendered.append(content),
    )

    render_city_holiday_summary([entry])

    assert len(rendered) == 1
    assert '<section class="city-holiday-shell">' in rendered[0]
    assert "19/08/2026" in rendered[0]
    assert "Bom &lt;Despacho&gt;" in rendered[0]
    assert "Bom <Despacho>" not in rendered[0]
    assert "Na rota: Bom Despacho (R.900)" in rendered[0]
    assert "Bom Despacho (R.900)" in rendered[0]
    assert "Na malha" not in rendered[0]


def test_monthly_calendar_shows_holiday_and_affected_route(monkeypatch) -> None:
    match = SimpleNamespace(
        date=date(2026, 12, 8),
        route_id=40,
        route_code="R.40",
        route_name="Itaúna",
        city="Mateus Leme",
        name="Imaculada Conceição",
        holiday_type="Municipal",
    )
    rendered: list[str] = []
    monkeypatch.setattr(
        "ui.spreadsheet.st.markdown",
        lambda content, **kwargs: rendered.append(content),
    )

    render_monthly_route_holiday_calendar(date(2026, 12, 7), [match])

    assert len(rendered) == 1
    assert "Calendário mensal de feriados nas rotas" in rendered[0]
    assert "DEZEMBRO 2026" in rendered[0]
    assert 'id="monthly-route-export"' in rendered[0]
    assert "Imaculada Conceição" in rendered[0]
    assert "Itaúna (R.40)" in rendered[0]
    assert "Mateus Leme" in rendered[0]
    assert "1 rota afetada no mês" in rendered[0]


def test_png_export_controls_target_both_visuals(monkeypatch) -> None:
    rendered: list[tuple[str, int]] = []
    monkeypatch.setattr(
        "ui.spreadsheet.components.html",
        lambda content, height: rendered.append((content, height)),
    )

    render_png_export_controls(date(2026, 12, 7), date(2027, 1, 1))

    assert len(rendered) == 1
    content, height = rendered[0]
    assert height == 68
    assert "weekly-route-export" in content
    assert "monthly-route-export" in content
    assert "grade-semanal-2026-12-07.png" in content
    assert "calendario-feriados-2027-01.png" in content
    assert "html2canvas.min.js" in content
    assert "detail.open = true" in content
    assert "detail.open = false" in content
    assert "paginatedRowGroups" in content
    assert "-parte-${index + 1}.png" in content
