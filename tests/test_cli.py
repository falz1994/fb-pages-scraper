"""Tests de helpers de la CLI (sin navegador)."""

from fbscraper.cli import _since_filter, mask_proxy, page_display_name
from fbscraper.config import Page
from fbscraper.storage import to_row


def test_mask_proxy_oculta_credenciales():
    assert mask_proxy("http://user:pass@host:8080") == "http://***@host:8080"
    assert mask_proxy("http://host:8080") == "http://host:8080"
    assert mask_proxy("") == ""


def test_page_display_name_desde_slug():
    assert page_display_name(Page("https://www.facebook.com/mi-pagina")) == "mi-pagina"
    assert page_display_name(Page("https://www.facebook.com/x", "Nombre")) == "Nombre"


def test_page_display_name_perfil_por_id():
    nombre = page_display_name(Page("https://www.facebook.com/profile.php?id=10001234"))
    assert nombre == "perfil-10001234"


def test_since_filter():
    records = [{"date": "2025-11-01"}, {"date": "2025-12-01"}, {"date": ""}]
    assert len(_since_filter(records, "2025-11-15")) == 2  # incluye el sin fecha
    assert _since_filter(records, "") == records


def test_to_row_serializa_imagenes():
    fila = to_row({
        "page": "P", "page_url": "u", "kind": "post", "date": "2025-11-24",
        "text": "hola", "images": ["a", "b"], "url": "x",
    })
    assert fila["images"] == "a;b"
    assert fila["image_count"] == 2
    assert fila["kind"] == "post"
