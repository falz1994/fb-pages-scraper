"""Fotos de álbumes de una página (fase opcional, ``--with-photos``).

Muchas páginas comerciales no publican "posts": suben fotos a un álbum, y esas
fotos son sus publicaciones. Esta fase recorre ``/photos`` de la página, junta
los links de las fotos y, por cada una, guarda imagen + fecha + caption.

Es *best effort* a propósito: Facebook cambia el layout de álbumes seguido y un
fallo acá no debe costar los posts (por eso la fase es independiente y por
defecto está apagada).
"""

from __future__ import annotations

import re
import time

from bs4 import BeautifulSoup

from . import browser as br
from . import session
from .config import Config
from .dates import find_date_in_text, normalize_date
from .posts import extract_clean_description
from .storage import clean_url

# Formatos de URL de una foto individual (no del índice de álbumes):
#   /photo.php?fbid=123&set=...
#   /pagina/photos/a.123456/789012/
#   /pagina/photo/?fbid=123
_PHOTO_URL_RE = re.compile(
    r"(?:photo\.php\?(?:.*&)?fbid=|/photo/\?|/photos/[^/]+/\d+)", re.IGNORECASE
)
_SKIP_PATH = re.compile(r"/(posts|videos|reels|story|photos_albums)/", re.IGNORECASE)


def _photo_links(html: str, limit: int = 80) -> list[str]:
    """Links de fotos individuales presentes en el HTML del álbum."""
    soup = BeautifulSoup(html, "lxml")
    out, seen = [], set()
    for anchor in soup.find_all("a", href=True):
        href = anchor["href"]
        if not href.startswith("http") or _SKIP_PATH.search(href):
            continue
        if not _PHOTO_URL_RE.search(href):
            continue
        url = clean_url(href)
        key = url.split("?")[0]
        if key in seen:
            continue
        seen.add(key)
        out.append(url)
        if len(out) >= limit:
            break
    return out


def _largest_image(soup) -> str:
    """Imagen más grande del visor de fotos (por tamaño declarado)."""
    best, best_area = "", 0
    for img in soup.find_all("img", src=True):
        src = img["src"]
        if "scontent" not in src:
            continue
        area = 0
        style = img.get("style", "") or ""
        match = re.search(r"width:\s*(\d+)px", style)
        if match:
            area = int(match.group(1))
        if area >= best_area:
            best, best_area = src, area
    if best:
        return best
    meta = soup.find("meta", property="og:image")
    return meta["content"] if meta and meta.get("content") else ""


def _photo_date(soup, page) -> str:
    for span in soup.find_all("span", class_="f5"):
        found = find_date_in_text(span.get_text(strip=True))
        if found:
            return found
    try:
        body = page.inner_text("body")[:4000]
    except Exception:
        body = ""
    return find_date_in_text(body)


def scrape_photos(context, page_url: str, page_name: str, cfg: Config, store,
                  log=print) -> dict:
    """Recorre ``/photos`` de la página y guarda las fotos nuevas."""
    summary = {"page": page_name, "url": page_url, "found": 0, "saved": 0,
               "error": "", "kind": "photos"}
    page = None
    try:
        page = br.new_page(context)
        photos_url = page_url.rstrip("/") + "/photos"
        br.goto(page, photos_url, cfg)
        page.wait_for_timeout(cfg.page_wait_ms)
        br.dismiss_popup(page)
        page.wait_for_timeout(1_500)

        if session.is_wall(page.content()[:8000], page.url):
            summary["error"] = "login wall o checkpoint"
            log(f"  [!] {page_name}: álbum con muro de sesión")
            return summary

        for _ in range(max(1, cfg.max_scrolls)):
            page.mouse.wheel(0, 2_600)
            page.wait_for_timeout(cfg.scroll_pause_ms)

        links = _photo_links(page.content(), limit=max(1, cfg.max_photos_per_page))
        summary["found"] = len(links)
        log(f"  [+] {page_name}: {len(links)} foto(s) en el álbum")

        for index, link in enumerate(links, 1):
            try:
                br.goto(page, link, cfg)
                page.wait_for_timeout(2_500)
                soup = BeautifulSoup(page.content(), "lxml")

                image = _largest_image(soup)
                if not image:
                    continue
                raw_date = _photo_date(soup, page)
                body = soup.find("body")
                caption = extract_clean_description(body, cfg.min_text_length) if body else ""
                record = {
                    "page": page_name,
                    "page_url": page_url,
                    "kind": "photo",
                    "date": normalize_date(raw_date) if raw_date else "",
                    "raw_date": raw_date,
                    "text": caption[:2000],
                    "images": [image],
                    "url": clean_url(link),
                    "post_id": "",
                }
                if store.add(record):
                    summary["saved"] += 1
                if index % 10 == 0:
                    log(f"    [fotos] {index}/{len(links)} ({summary['saved']} nuevas)")
                time.sleep(0.6)
            except Exception:
                continue

        return summary
    except Exception as exc:  # pragma: no cover - depende de la red/FB
        summary["error"] = f"{type(exc).__name__}: {exc}"
        log(f"  [!] {page_name} (fotos): {summary['error']}")
        return summary
    finally:
        if page:
            try:
                page.close()
            except Exception:
                pass
