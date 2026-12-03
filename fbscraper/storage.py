"""Almacenamiento incremental: JSONL canónico + CSV de exportación.

Se guarda un registro por publicación en ``posts.jsonl`` a medida que se
extrae, así una corrida interrumpida no pierde nada y la siguiente retoma
donde quedó (deduplicando por página + fecha + texto + primera imagen).

``posts.csv`` se regenera con ``fbscraper export`` a partir del JSONL.
"""

from __future__ import annotations

import csv
import json
import re
import threading
import unicodedata
import urllib.parse
from datetime import datetime
from pathlib import Path

CSV_FIELDS = [
    "page",
    "page_url",
    "kind",
    "post_id",
    "url",
    "date",
    "raw_date",
    "text",
    "images",
    "image_count",
    "scraped_at",
]


def normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFC", str(text or ""))
    return re.sub(r"\s+", " ", text).strip()


def clean_url(url: str) -> str:
    """Quita parámetros de tracking de una URL de Facebook."""
    if not url:
        return ""
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return url
    query = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query) if not k.startswith("__")]
    return urllib.parse.urlunsplit((
        parts.scheme, parts.netloc, parts.path,
        urllib.parse.urlencode(query), parts.fragment or "",
    ))


def to_row(rec: dict) -> dict:
    """Convierte un registro JSONL en una fila de CSV."""
    images = rec.get("images") or []
    return {
        "page": rec.get("page", ""),
        "page_url": rec.get("page_url", ""),
        "kind": rec.get("kind", "post"),
        "post_id": rec.get("post_id", ""),
        "url": rec.get("url", ""),
        "date": rec.get("date", ""),
        "raw_date": rec.get("raw_date", ""),
        "text": rec.get("text", ""),
        "images": ";".join(images),
        "image_count": len(images),
        "scraped_at": rec.get("scraped_at", ""),
    }


def image_key(url: str) -> str:
    """Identificador estable de una imagen de FB (sin query string)."""
    return (url or "").split("?")[0]


class PostStore:
    """Almacén incremental de publicaciones."""

    def __init__(self, output_dir: str | Path, prefix: str = "posts"):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.jsonl_path = self.output_dir / f"{prefix}.jsonl"
        self.csv_path = self.output_dir / f"{prefix}.csv"
        self._keys: set[tuple] = set()
        self._lock = threading.Lock()
        self.count_total = 0
        self.count_new = 0
        self.new_records: list[dict] = []
        self.load()

    # ------------------------------------------------------------------ carga
    def load(self) -> None:
        """Indexa lo ya guardado para no duplicar en una corrida nueva."""
        if not self.jsonl_path.exists():
            return
        with open(self.jsonl_path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                self.count_total += 1
                self._keys.add(self.key_for(rec))

    # --------------------------------------------------------------- claves
    @staticmethod
    def key_for(rec: dict) -> tuple:
        page_url = (rec.get("page_url") or rec.get("page") or "").strip()
        if rec.get("kind") == "photo":
            return ("photo", page_url, clean_url(rec.get("url", "")),
                    image_key((rec.get("images") or [""])[0]))
        return (
            "post",
            page_url,
            rec.get("date", ""),
            normalize_text(rec.get("text", ""))[:80],
            image_key((rec.get("images") or [""])[0]) if rec.get("images") else "",
        )

    def has(self, rec: dict) -> bool:
        with self._lock:
            return self.key_for(rec) in self._keys

    # --------------------------------------------------------------- escritura
    def add(self, rec: dict) -> bool:
        """Agrega un registro si es nuevo. Devuelve True si se guardó."""
        key = self.key_for(rec)
        with self._lock:
            if key in self._keys:
                return False
            rec = dict(rec)
            rec.setdefault("scraped_at", datetime.now().isoformat(timespec="seconds"))
            rec["images"] = list(rec.get("images") or [])
            with open(self.jsonl_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            self._keys.add(key)
            self.count_total += 1
            self.count_new += 1
            self.new_records.append(rec)
        return True

    # ---------------------------------------------------------------- export
    def iter_records(self):
        if not self.jsonl_path.exists():
            return
        with open(self.jsonl_path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    yield json.loads(line)
                except json.JSONDecodeError:
                    continue

    def export_csv(self, path: str | Path | None = None,
                   records: list[dict] | None = None) -> Path:
        """Regenera el CSV (por defecto, todo el JSONL) ordenado por fecha desc."""
        dest = Path(path) if path else self.csv_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        rows = list(self.iter_records()) if records is None else list(records)
        rows.sort(key=lambda r: (r.get("page", ""), r.get("date", "")), reverse=False)
        rows.sort(key=lambda r: r.get("date", ""), reverse=True)

        with open(dest, "w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS, extrasaction="ignore")
            writer.writeheader()
            for rec in rows:
                writer.writerow(to_row(rec))
        return dest


def dedup_in_file(path: str | Path) -> int:
    """Reescribe un JSONL sin registros repetidos. Devuelve cuántos quitó."""
    p = Path(path)
    if not p.exists():
        return 0
    seen: set[tuple] = set()
    keep: list[str] = []
    removed = 0
    with open(p, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                removed += 1
                continue
            key = PostStore.key_for(rec)
            if key in seen:
                removed += 1
                continue
            seen.add(key)
            keep.append(json.dumps(rec, ensure_ascii=False))
    if removed:
        p.write_text("\n".join(keep) + "\n", encoding="utf-8")
    return removed


# ===========================================================================
#  Marketplace: avisos + historial de precios/estado
# ===========================================================================
CANDIDATE_CSV_FIELDS = [
    "id",
    "title",
    "price",
    "currency",
    "price_text",
    "location",
    "created_at",
    "days_listed",
    "status",
    "city",
    "query",
    "category",
    "url",
    "seen_at",
]

LISTING_CSV_FIELDS = [
    "id",
    "title",
    "price",
    "currency",
    "price_text",
    "status",
    "condition",
    "description",
    "location",
    "seller",
    "seller_type",
    "seller_profile",
    "created_at",
    "days_listed",
    "posted_ago",
    "images",
    "image_count",
    "search_city",
    "search_query",
    "category",
    "url",
    "scraped_at",
]

# Campos que se refrescan en cada pasada (el resto es estático del aviso).
SNAPSHOT_FIELDS = ("price", "currency", "price_text", "status", "condition",
                   "days_listed", "is_live", "is_sold")


def _iter_jsonl(path: Path):
    if not path.exists():
        return
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def to_listing_row(rec: dict) -> dict:
    """Registro de aviso -> fila de CSV."""
    images = rec.get("images") or []
    return {
        "id": rec.get("id", ""),
        "title": rec.get("title", ""),
        "price": "" if rec.get("price") is None else rec.get("price"),
        "currency": rec.get("currency", ""),
        "price_text": rec.get("price_text", ""),
        "status": rec.get("status", ""),
        "condition": rec.get("condition", ""),
        "description": rec.get("description", ""),
        "location": rec.get("location", ""),
        "seller": rec.get("seller", ""),
        "seller_type": rec.get("seller_type", ""),
        "seller_profile": rec.get("seller_profile", ""),
        "created_at": rec.get("created_at", ""),
        "days_listed": "" if rec.get("days_listed") is None else rec.get("days_listed"),
        "posted_ago": rec.get("posted_ago", ""),
        "images": ";".join(images),
        "image_count": len(images),
        "search_city": rec.get("search_city", ""),
        "search_query": rec.get("search_query", ""),
        "category": rec.get("category", ""),
        "url": rec.get("url", ""),
        "scraped_at": rec.get("scraped_at", ""),
    }


class ListingStore:
    """Avisos de Marketplace: append-only, con historial de precio/estado.

    * ``marketplace.jsonl``: un registro por aviso (se agrega la primera vez).
    * ``marketplace_snapshots.jsonl``: una línea por captura de precio/estado.
    * ``marketplace_combos.jsonl``: qué combinación ciudad×búsqueda se corrió y
      cuándo (para no repetirlas todos los días).
    * ``marketplace.csv``: vista plana con el último snapshot de cada aviso.
    """

    def __init__(self, output_dir: str | Path, prefix: str = "marketplace"):
        self.dir = Path(output_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.jsonl_path = self.dir / f"{prefix}.jsonl"
        self.snapshots_path = self.dir / f"{prefix}_snapshots.jsonl"
        self.combos_path = self.dir / f"{prefix}_combos.jsonl"
        self.candidates_path = self.dir / f"{prefix}_candidates.jsonl"
        self.csv_path = self.dir / f"{prefix}.csv"
        self._lock = threading.Lock()
        self._rows: dict[str, dict] = {}
        self._combos: dict[tuple[str, str], dict] = {}
        self._candidatos: dict[str, dict] = {}
        self.new = 0
        self.load()

    # ------------------------------------------------------------- carga
    def load(self) -> None:
        for rec in _iter_jsonl(self.jsonl_path):
            item_id = str(rec.get("id") or "")
            if item_id:
                self._rows[item_id] = dict(rec)
        for snap in _iter_jsonl(self.snapshots_path):
            item_id = str(snap.get("id") or "")
            if item_id in self._rows:
                self._rows[item_id].update(
                    {k: v for k, v in snap.items() if k in SNAPSHOT_FIELDS}
                )
                self._rows[item_id]["scraped_at"] = snap.get("scraped_at", "")
        for combo in _iter_jsonl(self.combos_path):
            key = (combo.get("city", ""), combo.get("query", ""))
            self._combos[key] = combo
        for cand in _iter_jsonl(self.candidates_path):
            item_id = str(cand.get("id") or "")
            if item_id:
                self._candidatos[item_id] = dict(cand)

    # --------------------------------------------------------- candidatos
    def add_candidate(self, record: dict) -> bool:
        """Registra un aviso visto en la grilla (sin bajar la ficha todavía)."""
        item_id = str(record.get("id") or "")
        if not item_id or item_id in self._rows or item_id in self._candidatos:
            return False
        rec = dict(record)
        rec["id"] = item_id
        rec.setdefault("seen_at", datetime.now().isoformat(timespec="seconds"))
        with self._lock:
            with open(self.candidates_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            self._candidatos[item_id] = rec
        return True

    def candidates(self) -> dict[str, dict]:
        """Candidatos descubiertos que todavía no tienen ficha bajada."""
        return {k: v for k, v in self._candidatos.items() if k not in self._rows}

    def export_candidates_csv(self, path: str | Path | None = None) -> Path:
        dest = Path(path) if path else self.dir / "marketplace_candidates.csv"
        dest.parent.mkdir(parents=True, exist_ok=True)
        rows = sorted(self.candidates().values(),
                      key=lambda r: (r.get("created_at") or "", r.get("id") or ""),
                      reverse=True)
        with open(dest, "w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=CANDIDATE_CSV_FIELDS, extrasaction="ignore")
            writer.writeheader()
            for rec in rows:
                writer.writerow({
                    "id": rec.get("id", ""),
                    "title": rec.get("title", ""),
                    "price": "" if rec.get("price") is None else rec.get("price"),
                    "currency": rec.get("currency", ""),
                    "price_text": rec.get("price_text", ""),
                    "location": rec.get("location", ""),
                    "created_at": rec.get("created_at", ""),
                    "days_listed": "" if rec.get("days_listed") is None else rec.get("days_listed"),
                    "status": rec.get("status", ""),
                    "city": rec.get("search_city", ""),
                    "query": rec.get("search_query", ""),
                    "category": rec.get("category", ""),
                    "url": rec.get("url", ""),
                    "seen_at": rec.get("seen_at", ""),
                })
        return dest

    # ------------------------------------------------------------- avisos
    def ids(self) -> set[str]:
        return set(self._rows)

    def known(self, item_id: str) -> bool:
        return str(item_id) in self._rows

    def add(self, record: dict) -> bool:
        """Guarda un aviso (y su snapshot). Devuelve True si era nuevo."""
        item_id = str(record.get("id") or "")
        if not item_id:
            return False
        stamp = datetime.now().isoformat(timespec="seconds")
        listing = dict(record)
        listing["scraped_at"] = stamp
        snapshot = {key: record.get(key) for key in SNAPSHOT_FIELDS}
        snapshot["id"] = item_id
        snapshot["scraped_at"] = stamp

        with self._lock:
            is_new = item_id not in self._rows
            with open(self.jsonl_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(listing, ensure_ascii=False) + "\n")
            with open(self.snapshots_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(snapshot, ensure_ascii=False) + "\n")
            merged = dict(self._rows.get(item_id, {}))
            merged.update(listing)
            merged.update(snapshot)
            self._rows[item_id] = merged
            if is_new:
                self.new += 1
        return is_new

    def price_history(self, item_id: str) -> list[dict]:
        """Serie de precios/estado de un aviso, en orden de captura."""
        out = [s for s in _iter_jsonl(self.snapshots_path) if str(s.get("id")) == str(item_id)]
        return out

    # ------------------------------------------------------------ combos
    def combos_done(self, days: float) -> set[tuple[str, str]]:
        """Combinaciones corridas en los últimos ``days`` días."""
        if days <= 0:
            return set()
        from datetime import date, timedelta

        limite = (date.today() - timedelta(days=int(days))).isoformat()
        return {key for key, rec in self._combos.items()
                if (rec.get("date") or "") >= limite}

    def mark_combo(self, city: str, query: str, found: int = 0) -> None:
        rec = {"city": city, "query": query,
               "date": datetime.now().strftime("%Y-%m-%d"), "found": found}
        with self._lock:
            with open(self.combos_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            self._combos[(city, query)] = rec

    # ------------------------------------------------------------- export
    def export_csv(self, path: str | Path | None = None) -> Path:
        dest = Path(path) if path else self.csv_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        rows = sorted(self._rows.values(),
                      key=lambda r: (r.get("created_at") or "", r.get("id") or ""),
                      reverse=True)
        with open(dest, "w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=LISTING_CSV_FIELDS, extrasaction="ignore")
            writer.writeheader()
            for rec in rows:
                writer.writerow(to_listing_row(rec))
        return dest
