"""Tests del almacén JSONL/CSV."""

import csv
import json

from fbscraper.storage import PostStore, dedup_in_file


def rec(**kwargs):
    base = {
        "page": "Página",
        "page_url": "https://www.facebook.com/pagina",
        "kind": "post",
        "date": "2025-11-24",
        "raw_date": "24 nov 2025",
        "text": "Texto de la publicación",
        "images": ["https://scontent.xx.fbcdn.net/a_n.jpg?oe=1"],
        "url": "https://www.facebook.com/pagina/posts/1",
        "post_id": "1",
    }
    base.update(kwargs)
    return base


def test_add_y_dedupe(tmp_path):
    store = PostStore(tmp_path)
    assert store.add(rec()) is True
    assert store.add(rec()) is False  # mismo post
    assert store.add(rec(date="2025-11-25")) is True  # distinta fecha
    assert store.count_total == 2
    assert store.count_new == 2


def test_dedupe_por_link_de_imagen_sin_query(tmp_path):
    store = PostStore(tmp_path)
    store.add(rec(images=["https://scontent.xx.fbcdn.net/a_n.jpg?oe=111"]))
    mismo = rec(images=["https://scontent.xx.fbcdn.net/a_n.jpg?oe=222"])
    assert store.has(mismo) is True


def test_reabrir_store_indexa_lo_guardado(tmp_path):
    PostStore(tmp_path).add(rec())
    store2 = PostStore(tmp_path)
    assert store2.count_total == 1
    assert store2.add(rec()) is False


def test_export_csv(tmp_path):
    store = PostStore(tmp_path)
    store.add(rec())
    store.add(rec(kind="photo", images=["https://scontent.xx.fbcdn.net/b_n.jpg"],
                  url="https://www.facebook.com/photo.php?fbid=9"))
    dest = store.export_csv()
    with open(dest, encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 2
    assert rows[0]["page"] == "Página"
    assert rows[0]["image_count"] in ("1", 1)
    assert ";" in rows[0]["images"] or rows[0]["images"].startswith("https")


def test_jsonl_es_valido(tmp_path):
    store = PostStore(tmp_path)
    store.add(rec())
    lines = store.jsonl_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    data = json.loads(lines[0])
    assert data["scraped_at"]
    assert isinstance(data["images"], list)


def test_dedup_in_file(tmp_path):
    path = tmp_path / "posts.jsonl"
    line = json.dumps(rec())
    path.write_text("\n".join([line, line, line]) + "\n", encoding="utf-8")
    assert dedup_in_file(path) == 2
    assert len(path.read_text(encoding="utf-8").strip().splitlines()) == 1
