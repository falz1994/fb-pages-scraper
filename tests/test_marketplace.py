"""Tests de Marketplace: parsers de grilla/ficha y almacén de avisos."""

import json
import time
from pathlib import Path

import pytest

from fbscraper.marketplace import (
    item_id_from_url,
    item_url,
    parse_grid,
    parse_item,
    search_url,
)
from fbscraper.storage import ListingStore

FIXTURES = Path(__file__).parent / "fixtures"
ITEM_ID = "1111111111111111"


def grid_html() -> str:
    return (FIXTURES / "marketplace_grid.html").read_text(encoding="utf-8")


def item_html() -> str:
    return (FIXTURES / "marketplace_item.html").read_text(encoding="utf-8")


def grid_json_html() -> str:
    return (FIXTURES / "marketplace_grid_json.html").read_text(encoding="utf-8")


# ------------------------------------------------------------------ URLs
def test_search_url():
    url = search_url("Ciudad Uno", "toyota hilux", "vehicles")
    assert url.startswith("https://www.facebook.com/marketplace/ciudad-uno/vehicles?")
    assert "query=toyota%20hilux" in url
    assert "sortBy=creation_time_descend" in url


def test_item_url_e_id():
    assert item_url(ITEM_ID) == f"https://www.facebook.com/marketplace/item/{ITEM_ID}/"
    assert item_id_from_url(f"https://www.facebook.com/marketplace/item/{ITEM_ID}/?ref=x") == ITEM_ID
    assert item_id_from_url("https://www.facebook.com/marketplace/item/999") == "999"
    assert item_id_from_url("https://www.facebook.com/marketplace/ciudad-uno/vehicles") == ""


# ------------------------------------------------------------------ grilla
def test_parse_grid_respaldo_por_enlaces():
    # Fixture sin JSON embebido: se leen los enlaces /marketplace/item/<id>.
    items = parse_grid(grid_html())
    assert [i["id"] for i in items] == [
        "1111111111111111", "2222222222222222", "3333333333333333",
    ]


def test_parse_grid_respaldo_asocia_creation_time():
    items = {i["id"]: i for i in parse_grid(grid_html())}
    assert items["1111111111111111"]["created_ts"] == 1796000000
    assert items["2222222222222222"]["created_ts"] == 1795000000
    assert items["3333333333333333"]["created_ts"] is None


def test_parse_grid_lee_el_json_embebido():
    items = parse_grid(grid_json_html())
    assert len(items) == 2
    primero = items[0]
    assert primero["id"] == "1111111111111111"
    assert primero["title"] == "Toyota Hilux 2019 4x4"
    assert primero["price"] == 12500.0
    assert primero["currency"] == "USD"
    assert primero["location"] == "Ciudad Uno"
    assert primero["created_ts"] == 1796000000
    assert primero["status"] == "live"
    segundo = items[1]
    assert segundo["status"] == "sold"
    assert segundo["currency"] == "NIO"


def test_parse_grid_vacio():
    assert parse_grid("") == []
    assert parse_grid("<html><body>sin avisos</body></html>") == []


# ------------------------------------------------------------------ ficha
def test_parse_item_completo():
    record = parse_item(item_html(), ITEM_ID)
    assert record is not None
    assert record["title"] == "Toyota Hilux 2019 4x4"
    assert record["price"] == 12500.0
    assert record["currency"] == "USD"
    assert record["price_text"] == "US$12,500"
    assert record["status"] == "live"
    assert record["condition"] == "Usado - bueno"
    assert record["condition_code"] == "PC_USED_GOOD"
    assert record["location"] == "Ciudad de ejemplo, País"
    assert record["seller"] == "Vendedor de prueba"
    assert record["seller_type"] == "PRIVATE_SELLER"
    assert record["seller_profile"] == "User"
    assert record["created_ts"] == 1796000000
    assert record["created_at"].startswith("2026-")
    assert record["is_live"] is True and record["is_sold"] is False
    assert "papeles" in record["description"]


def test_parse_item_imagenes_portada_primero():
    record = parse_item(item_html(), ITEM_ID)
    assert record["image_count"] >= 3
    assert record["images"][0].endswith("portada_n.jpg?oe=1")
    assert any("foto2_n.jpg" in url for url in record["images"])
    assert any("foto3_n.jpg" in url for url in record["images"])


def test_parse_item_sold():
    html = item_html().replace('"is_sold": false', '"is_sold": true')
    record = parse_item(html, ITEM_ID)
    assert record["status"] == "sold"


def test_parse_item_sin_json_usa_og():
    html = (item_html()
            .replace('<script type="application/json" data-sjs="1">', "<!--")
            .replace("</script>", "-->"))
    record = parse_item(html, ITEM_ID)
    assert record is not None
    assert record["status"] == "sin_json"
    assert record["title"] == "Toyota Hilux 2019 4x4"
    assert record["images"][0].endswith("portada_n.jpg?oe=1")


def test_parse_item_vacio():
    assert parse_item("<html><body>nada</body></html>", ITEM_ID) is None


def test_parse_item_precio_gratis():
    html = item_html().replace('"US$12,500"', '"FREE"')
    record = parse_item(html, ITEM_ID)
    assert record["price"] is None
    assert record["price_text"] == "Gratis"


# ------------------------------------------------------------------ store
def _record(item_id=ITEM_ID, price=12500.0, status="live"):
    return {
        "id": item_id, "url": item_url(item_id), "status": status,
        "title": "Toyota Hilux", "description": "d", "price": price,
        "currency": "USD", "price_text": "US$12,500", "condition": "",
        "condition_code": "", "location": "Ciudad Uno", "seller": "v",
        "seller_type": "", "seller_profile": "", "created_ts": 1796000000,
        "created_at": "2026-11-30T00:00:00+00:00", "days_listed": 1.0,
        "posted_ago": "hace 1 día", "is_live": True, "is_sold": False,
        "images": ["https://scontent/f1.jpg"], "image_count": 1,
        "search_city": "ciudad-uno", "search_query": "toyota", "category": "vehicles",
    }


def test_listing_store_alta_y_dedupe(tmp_path):
    store = ListingStore(tmp_path)
    assert store.add(_record()) is True
    assert store.add(_record()) is False
    assert store.ids() == {ITEM_ID}
    assert store.new == 1


def test_listing_store_refresco_actualiza_precio(tmp_path):
    store = ListingStore(tmp_path)
    store.add(_record(price=12500.0))
    store.add(_record(price=11000.0))  # refresh: mismo id, precio nuevo
    filas = list(ListingStore(tmp_path)._rows.values())
    assert filas[0]["price"] == 11000.0
    assert len(store.price_history(ITEM_ID)) == 2


def test_listing_store_export_csv(tmp_path):
    import csv

    store = ListingStore(tmp_path)
    store.add(_record())
    dest = store.export_csv()
    with open(dest, encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 1
    assert rows[0]["id"] == ITEM_ID
    assert rows[0]["image_count"] == "1"
    assert rows[0]["search_query"] == "toyota"


def test_combos_done_y_mark(tmp_path):
    store = ListingStore(tmp_path)
    assert store.combos_done(7) == set()
    store.mark_combo("ciudad-uno", "toyota", 24)
    assert ("ciudad-uno", "toyota") in store.combos_done(7)
    assert store.combos_done(0) == set()
    # se recuperan al reabrir
    assert ("ciudad-uno", "toyota") in ListingStore(tmp_path).combos_done(7)


def test_jsonl_valido(tmp_path):
    store = ListingStore(tmp_path)
    store.add(_record())
    lines = store.jsonl_path.read_text(encoding="utf-8").strip().splitlines()
    data = json.loads(lines[0])
    assert data["scraped_at"]
    snap = json.loads(store.snapshots_path.read_text(encoding="utf-8").strip())
    assert snap["id"] == ITEM_ID and snap["price"] == 12500.0


def test_candidates_se_descubren_y_se_exportan(tmp_path):
    store = ListingStore(tmp_path)
    cand = {"id": "999", "title": "Aviso", "price": 100.0, "currency": "USD",
            "price_text": "US$100", "location": "Ciudad Dos", "created_at": "2026-11-30T00:00:00+00:00",
            "days_listed": 1.0, "status": "live", "search_city": "ciudad-dos",
            "search_query": "moto", "category": "vehicles",
            "url": "https://www.facebook.com/marketplace/item/999/"}
    assert store.add_candidate(cand) is True
    assert store.add_candidate(cand) is False
    assert "999" in store.candidates()
    dest = store.export_candidates_csv()
    import csv

    with open(dest, encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 1
    assert rows[0]["city"] == "ciudad-dos"


def test_candidato_deja_de_estar_pendiente_al_bajar_la_ficha(tmp_path):
    store = ListingStore(tmp_path)
    store.add_candidate({"id": ITEM_ID, "title": "x"})
    assert ITEM_ID in store.candidates()
    store.add(_record())
    assert ITEM_ID not in store.candidates()
