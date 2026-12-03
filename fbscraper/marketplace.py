"""Facebook Marketplace: descubrimiento por grilla y ficha pública.

Marketplace se scrapea distinto que un muro de página:

* la **grilla** (`/marketplace/{ciudad}/{categoría}?query=…`) devuelve ~24 avisos
  por combinación ciudad × búsqueda. Cada aviso aparece como
  ``/marketplace/item/<id>`` y su fecha en un ``"creation_time"`` cercano.
* la **ficha** (`/marketplace/item/<id>/`) trae un JSON embebido con precio,
  moneda, descripción, condición, ubicación, vendedor, estado
  (``is_live``/``is_sold``) y fotos.

Las dos cosas responden **sin sesión** (medido: ~2,5 avisos/s con 6-8 hilos), así
que no hace falta navegador ni gastar la cuenta. Si Facebook devuelve vacío,
casi siempre es porque falta ``curl_cffi`` (ver `fbscraper/http.py`).
"""

from __future__ import annotations

import html as _html
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

from .config import Config
from .http import Fetcher

DEFAULT_CATEGORY = "vehicles"

RE_ITEM_ID = re.compile(r"/marketplace/item/(\d+)")
RE_CREATION = re.compile(r'"creation_time":(\d+)')
RE_JSON_BLOCK = re.compile(r'<script type="application/json"[^>]*>(.*?)</script>', re.S)
RE_OG = re.compile(r'<meta[^>]+property="og:(\w+)"[^>]+content="([^"]*)"')
RE_PHOTO_URI = re.compile(r'"uri":"(https:\\/\\/scontent[^"]+)"')

CONDITIONS = {
    "NEW": "Nuevo",
    "USED": "Usado",
    "PC_NEW": "Nuevo",
    "PC_USED_LIKE_NEW": "Usado - como nuevo",
    "PC_USED_GOOD": "Usado - bueno",
    "PC_USED_FAIR": "Usado - regular",
    "PC_USED": "Usado",
}


# ------------------------------------------------------------------ URLs
def search_url(city: str, query: str, category: str = DEFAULT_CATEGORY) -> str:
    """URL de la grilla para una combinación ciudad × búsqueda."""
    city = (city or "").strip().lower().replace(" ", "-")
    category = (category or DEFAULT_CATEGORY).strip().strip("/") or DEFAULT_CATEGORY
    url = f"https://www.facebook.com/marketplace/{city}/{category}"
    params = []
    if query:
        params.append("query=" + query.strip().replace(" ", "%20"))
    params.append("sortBy=creation_time_descend")
    return url + "?" + "&".join(params)


def item_url(item_id: str) -> str:
    return f"https://www.facebook.com/marketplace/item/{item_id}/"


def item_id_from_url(url: str) -> str:
    match = RE_ITEM_ID.search(url or "") or re.search(r"[?&]id=(\d+)", url or "")
    return match.group(1) if match else ""


# ------------------------------------------------------------------ parsers
def _price(raw: dict) -> tuple[float | None, str, str, bool]:
    """(monto, moneda, texto, es_gratis) de un objeto ``listing_price``."""
    price_obj = raw.get("listing_price") or {}
    try:
        amount = float(price_obj.get("amount") or 0)
    except (TypeError, ValueError):
        amount = 0.0
    currency = (price_obj.get("currency") or "").upper()
    text = (_text(raw.get("formatted_price"))
            or price_obj.get("formatted_amount") or "")
    if not text and amount:
        text = f"{currency}{amount:,.0f}"
    free = str(text).upper().startswith(("FREE", "GRATIS"))
    return (None if free else (amount or None)), ("" if free else currency), \
        ("Gratis" if free else text), free


def _preview(listing: dict) -> dict:
    """Resumen de un aviso tal como aparece en la grilla (sin ficha)."""
    price, currency, price_text, _free = _price(listing)
    created = listing.get("creation_time")
    created_ts = int(created) if isinstance(created, (int, float)) and created > 0 else None
    location = (_text(listing.get("location_text"))
                or _text(((listing.get("location") or {}).get("reverse_geocode") or {})
                         .get("city"))
                or "")
    return {
        "id": str(listing.get("id") or ""),
        "url": item_url(str(listing.get("id") or "")),
        "title": (listing.get("marketplace_listing_title")
                  or listing.get("custom_title") or "").strip(),
        "price": price,
        "currency": currency,
        "price_text": price_text,
        "location": location,
        "created_ts": created_ts,
        "created_at": (datetime.fromtimestamp(created_ts, tz=timezone.utc)
                       .isoformat(timespec="seconds") if created_ts else ""),
        "is_live": listing.get("is_live"),
        "is_sold": listing.get("is_sold"),
        "status": ("sold" if listing.get("is_sold")
                   else ("gone" if listing.get("is_live") is False else "live")),
    }


def parse_grid(html: str) -> list[dict]:
    """Avisos de una página de la grilla, en orden de aparición.

    La grilla actual publica el objeto completo del aviso dentro de sus bloques
    ``<script type="application/json">`` (título, precio, fecha, ubicación). Si
    el layout cambia y no hay JSON, se cae al método viejo: leer los enlaces
    ``/marketplace/item/<id>`` y emparejarlos con el ``"creation_time"`` más
    cercano.
    """
    if not html:
        return []

    avisos: dict[str, dict] = {}
    for bloque in RE_JSON_BLOCK.findall(html):
        if "marketplace_listing_title" not in bloque:
            continue
        try:
            data = json.loads(bloque)
        except json.JSONDecodeError:
            continue
        for listing in _walk(data):
            item_id = str(listing.get("id") or "")
            if not item_id or item_id in avisos:
                continue
            avisos[item_id] = _preview(listing)
    if avisos:
        return list(avisos.values())

    # --- respaldo: enlaces + creation_time ---
    fechas = [(int(m.group(1)), m.start()) for m in RE_CREATION.finditer(html)]
    salida: list[dict] = []
    vistos: set[str] = set()
    for match in RE_ITEM_ID.finditer(html):
        item_id = match.group(1)
        if item_id in vistos:
            continue
        vistos.add(item_id)
        ts = next((ts for ts, pos in fechas if pos > match.start()), None)
        salida.append({"id": item_id, "url": item_url(item_id), "title": "",
                       "price": None, "currency": "", "price_text": "",
                       "location": "", "created_ts": ts,
                       "created_at": (datetime.fromtimestamp(ts, tz=timezone.utc)
                                      .isoformat(timespec="seconds") if ts else ""),
                       "is_live": None, "is_sold": None, "status": ""})
    return salida


def _walk(node):
    """Recorre un JSON y devuelve los dicts que parecen un aviso."""
    if isinstance(node, dict):
        if "marketplace_listing_title" in node and node.get("id"):
            yield node
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk(value)


def _listing_object(html: str, item_id: str) -> dict | None:
    """Objeto del aviso dentro de los ``<script type="application/json">``."""
    mejor = None
    for bloque in RE_JSON_BLOCK.findall(html):
        if item_id not in bloque:
            continue
        try:
            data = json.loads(bloque)
        except json.JSONDecodeError:
            continue
        for candidate in _walk(data):
            if str(candidate.get("id")) != str(item_id):
                continue
            if mejor is None or len(candidate) > len(mejor):
                mejor = candidate
    return mejor


def _text(value) -> str:
    """Extrae texto de un campo que FB a veces manda como str y a veces dict."""
    if isinstance(value, dict):
        return (value.get("text") or value.get("formatted_amount") or "").strip()
    return "" if value is None else str(value).strip()


def _images_from_html(html: str) -> list[str]:
    """Fotos desde el array ``listing_photos`` del HTML (corta balanceado)."""
    marker = '"listing_photos":'
    start = html.find(marker)
    if start < 0:
        return []
    i = start + len(marker)
    level, end = 0, None
    for k in range(i, min(len(html), i + 40_000)):
        if html[k] == "[":
            level += 1
        elif html[k] == "]":
            level -= 1
            if level == 0:
                end = k + 1
                break
    if not end:
        return []
    urls: list[str] = []
    for raw in RE_PHOTO_URI.findall(html[i:end]):
        url = _clean_image(raw)
        if url.startswith("http") and url not in urls:
            urls.append(url)
    return urls


def _clean_image(url) -> str:
    """URL de imagen sin entidades HTML ni escapes JSON."""
    url = _html.unescape(str(url or "")).replace("\\/", "/").strip()
    return url


def _size_score(url: str) -> int:
    """Área declarada en la URL (``ctp=s960x960``); 0 si no hay."""
    match = re.search(r"[cs]tp=[^&]*?(\d+)x(\d+)", url or "")
    if match:
        return int(match.group(1)) * int(match.group(2))
    match = re.search(r"width=(\d+)", url or "")
    return int(match.group(1)) if match else 0


def _dedupe_images(urls: list[str]) -> list[str]:
    """Una entrada por foto: si hay varias resoluciones, la más grande.

    Facebook devuelve la misma foto con ``ctp=p600x600`` y ``ctp=s960x960``;
    quedarse con las dos infla el campo ``images`` y duplica descargas.
    """
    orden: list[str] = []
    por_ruta: dict[str, str] = {}
    for url in urls:
        if not url:
            continue
        ruta = url.split("?")[0]
        if ruta not in por_ruta:
            por_ruta[ruta] = url
            orden.append(ruta)
        elif _size_score(url) > _size_score(por_ruta[ruta]):
            por_ruta[ruta] = url
    return [por_ruta[ruta] for ruta in orden]


def _images(listing: dict, html: str) -> list[str]:
    """Portada primero, después la galería; sin duplicados."""
    urls: list[str] = []

    def add(url) -> None:
        url = _clean_image(url)
        if url.startswith("http") and url not in urls:
            urls.append(url)

    add(((listing.get("primary_listing_photo") or {}).get("image") or {}).get("uri"))
    for foto in listing.get("listing_photos") or []:
        if isinstance(foto, dict):
            add(((foto.get("image") or {}).get("uri"))
                or foto.get("uri")
                or (foto.get("image") or {}).get("url"))
    if not urls:
        urls = _images_from_html(html)

    og_image = _clean_image(dict(RE_OG.findall(html)).get("image", ""))
    if og_image and og_image not in urls:
        urls.insert(0, og_image)
    return _dedupe_images(urls)


def _relative(seconds: float) -> str:
    seconds = max(0.0, seconds)
    if seconds < 3_600:
        return "recién publicado"
    if seconds < 86_400:
        horas = int(seconds // 3_600)
        return f"hace {horas} h"
    dias = int(seconds // 86_400)
    return f"hace {dias} día" + ("" if dias == 1 else "s")


def parse_item(html: str, item_id: str, url: str = "") -> dict | None:
    """Convierte la ficha pública en un registro. ``None`` si no hay datos.

    Hay dos caminos: el JSON embebido (completo) y, si el aviso ya no existe,
    las etiquetas ``og:*`` (sirven para detectar avisos caídos).
    """
    listing = _listing_object(html, item_id)
    og = dict(RE_OG.findall(html))
    ahora = time.time()

    if not listing:
        if not og.get("title"):
            return None
        return {
            "id": item_id,
            "url": url or item_url(item_id),
            "status": "sin_json",
            "title": og.get("title", ""),
            "description": og.get("description", ""),
            "price": None,
            "currency": "",
            "price_text": "",
            "condition": "",
            "condition_code": "",
            "location": "",
            "seller": "",
            "seller_type": "",
            "seller_profile": "",
            "created_ts": None,
            "created_at": "",
            "days_listed": None,
            "posted_ago": "",
            "is_live": None,
            "is_sold": None,
            "images": [_clean_image(og.get("image"))] if og.get("image") else [],
            "image_count": 1 if og.get("image") else 0,
        }

    amount, currency, price_text, _free = _price(listing)

    cond_code = (listing.get("condition") or "").strip()
    created = listing.get("creation_time")
    created_ts = int(created) if isinstance(created, (int, float)) and created > 0 else None

    seller = listing.get("marketplace_listing_seller") or {}
    images = _images(listing, html)

    is_live = listing.get("is_live")
    is_sold = listing.get("is_sold")
    if is_sold:
        status = "sold"
    elif is_live is False:
        status = "gone"
    else:
        status = "live"

    return {
        "id": item_id,
        "url": url or item_url(item_id),
        "status": status,
        "title": (listing.get("marketplace_listing_title")
                  or listing.get("custom_title") or "").strip(),
        "description": _text(listing.get("redacted_description")),
        "price": amount,
        "currency": currency,
        "price_text": price_text,
        "condition": CONDITIONS.get(cond_code, ""),
        "condition_code": cond_code,
        "location": (_text(listing.get("location_text"))
                     or _text((listing.get("location") or {}).get("location_text"))
                     or _text(((listing.get("location") or {}).get("reverse_geocode") or {})
                              .get("city"))
                     or ""),
        "seller": seller.get("name") or listing.get("dealership_name") or "",
        "seller_type": listing.get("vehicle_seller_type") or "",
        "seller_profile": seller.get("__typename") or "",
        "created_ts": created_ts,
        "created_at": (datetime.fromtimestamp(created_ts, tz=timezone.utc)
                       .isoformat(timespec="seconds") if created_ts else ""),
        "days_listed": round((ahora - created_ts) / 86_400, 1) if created_ts else None,
        "posted_ago": _relative(ahora - created_ts) if created_ts else "",
        "is_live": is_live,
        "is_sold": is_sold,
        "images": images[:12],
        "image_count": len(images),
    }


# ------------------------------------------------------------------ red
def discover_one(fetcher: Fetcher, city: str, query: str,
                 category: str = DEFAULT_CATEGORY) -> tuple[str, str, list[tuple[str, int | None]], str]:
    """Una combinación: devuelve (ciudad, búsqueda, [(id, ts)], error)."""
    response = fetcher.get(search_url(city, query, category))
    if not response.ok:
        return city, query, [], response.error or f"http_{response.status}"
    return city, query, parse_grid(response.text), ""


def fetch_one(fetcher: Fetcher, item_id: str) -> dict | None:
    """Baja y parsea la ficha de un aviso. ``None`` si no se pudo."""
    response = fetcher.get(item_url(item_id))
    if not response.ok:
        return None
    return parse_item(response.text, item_id)


# ------------------------------------------------------------------ corrida
def run(cfg: Config, cities: list[str], queries: list[str], store, log=print,
        category: str = DEFAULT_CATEGORY, days: float = 0, limit: int = 0,
        workers: int = 6, refresh: bool = False, download_images: bool = False,
        discover: bool = True, fetch: bool = True, force: bool = False) -> dict:
    """Corre descubrimiento + fichas y guarda en el almacén de avisos."""
    resumen = {"combos": 0, "candidatos": 0, "nuevos": 0, "fichas": 0,
               "errores": 0, "saltados": 0, "descargadas": 0, "csv": "", "error": ""}

    cities = [c for c in (cities or []) if c]
    queries = [q for q in (queries or []) if q]
    if discover and (not cities or not queries):
        resumen["error"] = "faltan ciudades o búsquedas"
        return resumen

    fetcher = Fetcher(timeout=cfg.marketplace_timeout_s, locale=cfg.locale)
    corte = time.time() - days * 86_400 if days else 0

    # ---------------------------------------------------------- descubrir
    if discover:
        combos = [(city, query) for city in cities for query in queries]
        if not force:
            hechos = store.combos_done(days)
            if hechos:
                combos = [c for c in combos if c not in hechos]
        resumen["combos"] = len(combos)
        log(f"[marketplace] descubriendo {len(combos)} combinación(es) "
            f"ciudad×búsqueda con {workers} hilos…")

        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            futures = [pool.submit(discover_one, fetcher, c, q, category) for c, q in combos]
            for done, future in enumerate(as_completed(futures), 1):
                city, query, items, error = future.result()
                if error:
                    resumen["errores"] += 1
                nuevos = 0
                for preview in items:
                    if corte and preview.get("created_ts") and preview["created_ts"] < corte:
                        continue
                    candidate = dict(preview)
                    candidate.update({"search_city": city, "search_query": query,
                                      "category": category})
                    candidate["days_listed"] = (
                        round((time.time() - preview["created_ts"]) / 86_400, 1)
                        if preview.get("created_ts") else None
                    )
                    if store.add_candidate(candidate):
                        nuevos += 1
                        resumen["nuevos"] += 1
                if not error:
                    store.mark_combo(city, query, nuevos)
                if done % 10 == 0 or done == len(combos):
                    log(f"  {done}/{len(combos)} combinaciones · "
                        f"{len(store.candidates())} candidato(s) · {resumen['errores']} errores")

    # ------------------------------------------------------------- fichas
    candidatos = store.candidates()
    conocidos = set() if refresh else store.ids()
    pendientes = [i for i in candidatos if i not in conocidos]
    if limit:
        pendientes = pendientes[:limit]
    resumen["candidatos"] = len(candidatos)
    resumen["saltados"] = len(candidatos) - len(pendientes)

    if not fetch:
        log(f"[marketplace] {len(candidatos)} candidato(s) descubiertos "
            f"(solo descubrimiento: no se bajan fichas)")
        resumen["csv"] = str(store.export_candidates_csv())
        return resumen

    log(f"[marketplace] {len(candidatos)} candidato(s) · {len(pendientes)} ficha(s) a bajar "
        f"· {resumen['saltados']} ya guardados")

    def _work(item_id: str):
        return item_id, fetch_one(fetcher, item_id)

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = [pool.submit(_work, item_id) for item_id in pendientes]
        for done, future in enumerate(as_completed(futures), 1):
            item_id, record = future.result()
            if not record:
                resumen["errores"] += 1
                continue
            preview = candidatos.get(item_id, {})
            record["search_city"] = preview.get("search_city", "")
            record["search_query"] = preview.get("search_query", "")
            record["category"] = category
            resumen["fichas"] += 1
            if store.add(record):
                if download_images and record.get("images"):
                    from .download import download_post_images

                    paths = download_post_images(
                        {"page": "marketplace",
                         "date": (record.get("created_at") or "")[:10],
                         "images": record["images"][:3]},
                        cfg.marketplace_images_dir, per_post=3,
                    )
                    resumen["descargadas"] += len(paths)
            if done % 40 == 0 or done == len(pendientes):
                log(f"  {done}/{len(pendientes)} fichas · {store.new} nuevas · "
                    f"{resumen['errores']} errores")

    resumen["csv"] = str(store.export_csv())
    return resumen
