"""Tests de normalización de fechas (sin red)."""

from datetime import datetime, timedelta

import pytest

from fbscraper.dates import (
    date_candidates_in_text,
    date_text_candidates,
    find_date_in_text,
    normalize_date,
    plausible_date_from_body,
)


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("24 nov 2025", "2025-11-24"),
        ("24 de noviembre de 2025", "2025-11-24"),
        ("22 sept 2025", "2025-09-22"),
        ("24/11/2025", "2025-11-24"),
        ("Nov 24 2025", "2025-11-24"),  # formato en-US (mes primero)
        ("hace 3 d", (datetime.now() - timedelta(days=3)).strftime("%Y-%m-%d")),
        ("5 d", (datetime.now() - timedelta(days=5)).strftime("%Y-%m-%d")),
        ("2 sem", (datetime.now() - timedelta(weeks=2)).strftime("%Y-%m-%d")),
        ("hace 4 h", datetime.now().strftime("%Y-%m-%d")),
        ("31 dic 2099", ""),          # futura: se descarta
        ("texto sin fecha", ""),
        ("", ""),
    ],
)
def test_normalize_date(raw, expected):
    assert normalize_date(raw) == expected


def test_normalize_date_english_month_with_day():
    assert normalize_date("dec 3 2025") == "2025-12-03"


def test_find_date_in_text_inside_sentence():
    encontrado = find_date_in_text("Publicado el 24 de noviembre de 2025 a las 11:21")
    assert normalize_date(encontrado) == "2025-11-24"


def test_find_date_in_text_relative():
    encontrado = find_date_in_text("hace 6 dias")
    assert normalize_date(encontrado) == (datetime.now() - timedelta(days=6)).strftime("%Y-%m-%d")


def test_date_text_candidates():
    candidatos = date_text_candidates("2025-11-24")
    assert "24 nov" in candidatos
    assert "nov 24" in candidatos
    assert "24 de noviembre" in candidatos


def test_date_candidates_in_text_order():
    texto = "Promo del 13 de diciembre de 2026. Publicado el 24 de noviembre de 2025."
    candidatos = date_candidates_in_text(texto)
    assert candidatos[0].lower().startswith("13 de diciembre")
    assert any("24 de noviembre" in c for c in candidatos)


def test_plausible_date_from_body_prefers_weekday_line():
    cuerpo = (
        "Página de ejemplo\n"
        "este viernes 13 de diciembre habrá descuentos\n"
        "jueves, 12 de noviembre de 2025 a las 11:21 am\n"
    )
    assert plausible_date_from_body(cuerpo) == "2025-11-12"


def test_plausible_date_from_body_rejects_future():
    assert plausible_date_from_body("31 de diciembre de 2099") == ""
