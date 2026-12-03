"""Extracción de publicaciones (posts) de páginas de Facebook.

Dos capas bien separadas:

1. **Parseo** (`extract_posts_from_html`): recibe el HTML del muro y devuelve
   una lista de publicaciones. No usa red ni navegador -> se puede testear con
   fixtures.
2. **Navegación** (`scrape_page`): Playwright abre la página, busca el link
   permanente de cada post haciendo click en su fecha y guarda el registro.

Los selectores son los del Facebook móvil (``m.facebook.com``), que es el que
sirve HTML simple y estable:

* contenedor del post ..... ``div[data-tracking-duration-id]`` (fallback: ``div.bg-s4``)
* fecha ................... ``span.f5``
* texto ................... ``div[data-mcomponent="TextArea"][data-type="text"]``
* imágenes ................ ``img[src*="scontent"]``
* link permanente ......... ``a[href*="/posts/"]`` junto a la fecha, o click
"""

from __future__ import annotations

import random
import re
import time
from urllib.parse import parse_qs, urlparse

from bs4 import BeautifulSoup

from . import browser as br
from . import session
from .config import Config
from .dates import date_text_candidates, find_date_in_text, normalize_date, raw_date_candidates
from .storage import clean_url, image_key, normalize_text

IMG_BLACKLIST = re.compile(
    r"benchmark|preferences|subscriber|bookmark|emoji|bible|georect", re.IGNORECASE
)

LINK_HINTS = ("/posts/", "/photos/", "/permalink/", "story_fbid", "/photo.php", "/photo/", "pfbid")

_UI_NOISE = {
    "me gusta", "comentar", "compartir", "enviar", "responder", "ver más",
    "ver mas", "ver menos", "see more", "see less", "seguir", "siguiendo",
    "guardar", "compartido", "me encanta", "me importa", "siguiente",
    "anterior", "whatsapp", "reproducir", "pausa", "silenciar", "en vivo",
    "patrocinado", "sponsored", "todos", "fotos", "videos", "reels",
}

_COUNTER_RE = re.compile(
    r"^\+?\d[\d.,\s]*\s*(mil|k|m)?\s*"
    r"(me gusta|comentarios?|compartidos?|reproducciones|visualizaciones|"
    r"likes?|comments?|shares?|views?|respuestas?)?$",
    re.IGNORECASE,
)
_PHONE_RE = re.compile(r"^\+?\d[\d\s().-]{6,}$")


# ============================================================ parseo de texto
def is_real_image(img) -> bool:
    """True si la etiqueta ``<img>`` es una foto real del post."""
    src = (img.get("src") or "")
    if not src or "scontent" not in src:
        return False
    return not IMG_BLACKLIST.search(src)


def should_skip_text(text: str, min_length: int = 6) -> bool:
    """Filtra ruido de la interfaz (fechas, contadores, botones)."""
    t = (text or "").strip()
    if len(t) < max(1, min_length):
        return True
    low = t.lower()
    if low in _UI_NOISE:
        return True
    if _COUNTER_RE.match(low):
        return True
    if _PHONE_RE.match(low) and len(re.sub(r"\D", "", low)) >= 7:
        return True
    if find_date_in_text(t) and len(t) < 24:
        return True
    return False


def _is_element_excluded(element, excluded_parents: set[int], root) -> bool:
    node = element.parent
    while node and node != root:
        if id(node) in excluded_parents:
            return True
        node = node.parent
    return False


def extract_clean_description(container, min_length: int = 6) -> str:
    """Texto del post: une los bloques de texto, sin botones ni nombre de página."""
    excluded: set[int] = set()
    # Encabezado del post (avatar + nombre + fecha) y barra de acciones
    for excl in container.find_all("div", class_=["bg-s8", "bg-s10", "bg-s11"]):
        node = excl.parent
        while node and node != container:
            excluded.add(id(node))
            node = node.parent

    parts: list[str] = []

    def _collect(found, min_len_override=None):
        for el in found:
            if _is_element_excluded(el, excluded, container):
                continue
            text = el.get_text(separator=" ", strip=True)
            if should_skip_text(text, min_len_override or min_length):
                continue
            parts.append(text)

    _collect(container.find_all("div", {
        "data-mcomponent": lambda v: v in ("TextArea", "ServerTextArea"),
        "data-type": "text",
    }))
    if not parts:
        _collect(container.find_all("div", class_="native-text"), min_length)
    if not parts:
        for span in container.find_all("span", class_="f1"):
            if _is_element_excluded(span, excluded, container):
                continue
            text = span.get_text(strip=True)
            if should_skip_text(text, min_length):
                continue
            if "Ver m" in text or "See more" in text:
                continue
            parts.append(text)

    if not parts:
        return ""

    seen: set[str] = set()
    unique: list[str] = []
    for t in parts:
        if t not in seen:
            seen.add(t)
            unique.append(t)
    desc = " ".join(unique)

    desc = re.sub(r"\.\.\.\s*(See more|Ver m[\u00e1]s)", "", desc)
    desc = re.sub(r"\u2026\s*(Ver m[\u00e1]s|See more)", "", desc)
    desc = re.sub(r"\s+Ver menos\s*", " ", desc)
    desc = re.sub(r"\s*WHATSAPP\s*", " ", desc, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", desc).strip()


def extract_date(container) -> str:
    """Fecha en texto (``"24 nov"``, ``"hace 3 h"``) del encabezado del post."""
    for span in container.find_all("span", class_="f5"):
        text = span.get_text(strip=True)
        match = find_date_in_text(text)
        if match:
            return match
    return find_date_in_text(container.get_text(separator=" ", strip=True))


# ============================================================ contenedores
def find_post_containers(html: str):
    """Devuelve ``(contenedores, estrategia)`` del HTML de un muro."""
    soup = BeautifulSoup(html, "lxml")

    tracking = soup.find_all("div", {"data-tracking-duration-id": True})
    found = [c for c in tracking if c.find("img", src=lambda s: s and "scontent" in s)]
    if found:
        return found, "data-tracking-duration-id"

    displayed = soup.find_all("div", class_=lambda c: c and "bg-s4" in c and "displayed" in c)
    found = [d for d in displayed if d.find("img", src=lambda s: s and "scontent" in s)]
    if found:
        return found, "bg-s4 displayed"

    fallback = soup.find_all("div", class_="bg-s4")
    found = [
        d for d in fallback
        if d.find("img", src=lambda s: s and "scontent" in s) and d.get("data-action-id")
    ]
    if found:
        return found, "bg-s4 fallback"

    return [], ""


def _images_in(node, limit: int = 25) -> list[str]:
    """URLs de las imágenes del post, sin duplicados y sin emojis/iconos."""
    out, seen = [], set()
    for img in node.find_all("img"):
        if not is_real_image(img):
            continue
        src = img.get("src", "")
        key = image_key(src)
        if key in seen:
            continue
        seen.add(key)
        out.append(src)
        if len(out) >= limit:
            break
    return out


def _distinct_dates(node) -> set[str]:
    """Fechas distintas dentro de un nodo (más de una => es un contenedor padre)."""
    found = set()
    for span in node.find_all("span", class_="f5"):
        text = find_date_in_text(span.get_text(strip=True))
        if text:
            found.add(normalize_date(text) or text)
    return found


def _dedupe_nested(posts: list[dict]) -> list[dict]:
    """Descarta el contenedor padre cuando contiene al hijo (evita duplicados).

    Facebook anida ``data-tracking-duration-id``: el contenedor externo abarca
    el post completo, el interno solo el cuerpo. Del par se conserva el que
    tiene el texto más corto (el interno), que es el que no arrastra texto de
    otros bloques.
    """
    result: list[dict] = []
    for post in posts:
        merged = False
        for index, kept in enumerate(result):
            if not (post["images"] and kept["images"]):
                continue
            if image_key(post["images"][0]) != image_key(kept["images"][0]):
                continue
            new_text, old_text = post["text"], kept["text"]
            if not new_text or not old_text:
                continue
            if new_text.startswith(old_text[:60]) or old_text.startswith(new_text[:60]):
                if len(new_text) < len(old_text):
                    result[index] = post
                merged = True
                break
        if not merged:
            result.append(post)
    return result


def _make_post(date_raw: str, desc: str, images: list[str], *, action_id: str = "",
               keep_all_images: bool = True) -> dict | None:
    """Arma el dict de una publicación o ``None`` si no es válida."""
    date_norm = normalize_date(date_raw)
    if not date_norm or not images:
        return None
    return {
        "kind": "post",
        "date": date_norm,
        "raw_date": date_raw,
        "text": desc[:4000],
        "images": images if keep_all_images else images[:1],
        "url": "",
        "post_id": "",
        "data_action_id": action_id,
    }


def extract_posts_from_html(html: str, processed_keys: set | None = None,
                            min_text_length: int = 6,
                            keep_all_images: bool = True) -> list[dict]:
    """Parsea el muro y devuelve las publicaciones encontradas.

    Requiere imagen + fecha: sin fecha no se puede deduplicar ni ordenar, y sin
    imagen la publicación suele ser un estado de texto que no interesa.
    """
    if processed_keys is None:
        processed_keys = set()

    soup = BeautifulSoup(html, "lxml")
    posts: list[dict] = []

    # ---- Estrategia 1: contenedores con data-tracking-duration-id ----------
    tracking = soup.find_all("div", {"data-tracking-duration-id": True})
    containers = [c for c in tracking if c.find("img", src=lambda s: s and "scontent" in s)]

    if containers:
        for node in containers:
            images = _images_in(node)
            if not images:
                continue
            # Un contenedor con varias fechas distintas abarca varios posts.
            if len(_distinct_dates(node)) > 1:
                continue
            raw_date = extract_date(node)
            desc = extract_clean_description(node, min_text_length)
            post = _make_post(raw_date, desc, images,
                              action_id=node.get("data-action-id", ""),
                              keep_all_images=keep_all_images)
            if not post:
                continue
            key = (post["date"], normalize_text(post["text"])[:80], image_key(post["images"][0]))
            if key in processed_keys:
                continue
            processed_keys.add(key)
            posts.append(post)
        # Si el layout es el nuevo, NO se cae a la estrategia 2: ese layout
        # devolvería el encabezado (nombre de página) como si fuera un post.
        return _dedupe_nested(posts)

    # ---- Estrategia 2: div.bg-s4 con el texto en un hermano ----------------
    candidates = []
    for div in soup.find_all("div", class_=lambda c: c and "bg-s4" in c and "displayed" in c):
        if div.find("img", src=lambda s: s and "scontent" in s):
            candidates.append(div)
    if not candidates:
        for div in soup.find_all("div", class_="bg-s4"):
            if div.find("img", src=lambda s: s and "scontent" in s) and div.get("data-action-id"):
                candidates.append(div)

    for node in candidates:
        text_node = node.find_previous_sibling("div")
        if not text_node or not extract_clean_description(text_node, min_text_length):
            text_node = node.find_next_sibling("div")

        header = text_node.find_previous_sibling("div") if text_node else None
        raw_date = extract_date(header) if header else ""
        if not raw_date and text_node:
            raw_date = extract_date(text_node)

        desc = extract_clean_description(text_node, min_text_length) if text_node else ""
        if not desc:
            desc = extract_clean_description(node, min_text_length)

        images = _images_in(node)
        if text_node:
            for src in _images_in(text_node):
                if image_key(src) not in {image_key(i) for i in images}:
                    images.append(src)

        post = _make_post(raw_date, desc, images,
                          action_id=(text_node or node).get("data-action-id", ""),
                          keep_all_images=keep_all_images)
        if not post:
            continue
        key = (post["date"], normalize_text(post["text"])[:80], image_key(post["images"][0]))
        if key in processed_keys:
            continue
        processed_keys.add(key)
        posts.append(post)

    return posts


# ============================================================ link permanente
def _candidate_terms(post_date: str, raw_date: str) -> list[str]:
    terms: list[str] = []
    if post_date:
        for text in date_text_candidates(post_date):
            terms.extend([text.lower(), text.lower().replace(" ", "")])
    if raw_date:
        terms.extend(raw_date_candidates(raw_date))
    return list(dict.fromkeys(t for t in terms if t))


def extract_post_url_from_html(html: str, post_date: str, raw_date: str = "") -> str:
    """Busca en el HTML un ``<a>`` cuya fecha coincida; devuelve su href."""
    terms = _candidate_terms(post_date, raw_date)
    if not terms:
        return ""

    soup = BeautifulSoup(html, "lxml")

    for span in soup.find_all("span", class_="f5"):
        span_text = span.get_text(strip=True).lower()
        if not span_text or not any(t in span_text or span_text.startswith(t) for t in terms):
            continue
        node = span.parent
        for _ in range(8):
            if node is None:
                break
            if node.name == "a" and node.get("href"):
                return clean_url(node["href"])
            for anchor in node.find_all("a", href=True, limit=5):
                href = anchor["href"]
                if any(k in href for k in LINK_HINTS):
                    return clean_url(href)
            node = node.parent

    for anchor in soup.find_all("a", href=True):
        href = anchor["href"]
        if not href.startswith("http"):
            continue
        label = (anchor.get("aria-label") or "").lower()
        text = (anchor.get_text(strip=True) or "").lower()
        combined = f"{label} {text}"
        if any(t in combined or combined.startswith(t) for t in terms):
            if any(k in href for k in LINK_HINTS):
                return clean_url(href)
    return ""


def post_id_from_url(url: str) -> str:
    """Extrae el id numérico del post de su URL permanente."""
    if not url:
        return ""
    query = parse_qs(urlparse(url).query)
    for param in ("story_fbid", "fbid", "id"):
        if query.get(param):
            value = query[param][0]
            if value.isdigit():
                return value
    match = re.search(r"/(?:posts|permalink|photo)/(\d+)", url)
    if match:
        return match.group(1)
    match = re.search(r"pfbid[A-Za-z0-9]+", url)
    return match.group(0) if match else ""


# ============================================================ navegación
def _ensure_page_ok(page, target_url: str, cfg: Config) -> None:
    """Si la pestaña se perdió (login, blank), vuelve a la página."""
    try:
        url = page.url
        if url == "about:blank" or session.is_login_url(url):
            br.goto(page, target_url, cfg)
            page.wait_for_timeout(3_000)
            br.dismiss_popup(page)
    except Exception:
        pass


def _back(page, target_url: str, cfg: Config) -> None:
    """Vuelve al muro después de abrir un post."""
    try:
        page.go_back(wait_until="domcontentloaded", timeout=15_000)
    except Exception:
        try:
            br.goto(page, target_url, cfg)
        except Exception:
            pass
    page.wait_for_timeout(1_500)
    br.dismiss_popup(page)


def open_posts_page(context, page_url: str, cfg: Config, retries: int = 3):
    """Abre el muro de una página y devuelve la pestaña lista (o ``None``)."""
    for _ in range(max(1, retries)):
        page = None
        try:
            page = br.new_page(context)
            br.goto(page, page_url, cfg)
            page.wait_for_timeout(cfg.page_wait_ms)
            br.dismiss_popup(page)
            page.wait_for_timeout(1_500)

            if session.is_login_page(page):
                try:
                    page.reload(wait_until="networkidle", timeout=30_000)
                    page.wait_for_timeout(2_500)
                except Exception:
                    pass
                if session.is_login_page(page):
                    page.close()
                    continue

            br.click_see_more(page)
            page.wait_for_timeout(1_500)
            br.press_arrows(page, "ArrowUp", times=5, wait_ms=250)
            br.click_see_more(page)
            return page
        except Exception:
            try:
                if page:
                    page.close()
            except Exception:
                pass
    return None


def _try_click_container(page, action_id: str, current_url: str, wall_url: str,
                         cfg: Config) -> str:
    """Click en el contenedor del post; devuelve la URL o ``""``."""
    if not action_id:
        return ""
    try:
        _ensure_page_ok(page, wall_url, cfg)
        selector = f'[data-action-id="{action_id}"]'
        if page.locator(selector).count() == 0:
            return ""
        page.click(selector)
        page.wait_for_timeout(3_000)
        for pattern, timeout in (("**/posts/**", 5_000), ("**/story.php**", 3_000)):
            try:
                page.wait_for_url(pattern, timeout=timeout)
            except Exception:
                pass
        page.wait_for_timeout(1_000)
        post_url = page.url
        if session.is_login_url(post_url):
            return "LOGIN_WALL"
        _back(page, wall_url, cfg)
        if post_url != current_url and any(k in post_url for k in LINK_HINTS):
            return post_url
        return ""
    except Exception:
        return ""


def _try_click_date_container(page, raw_date: str, current_url: str, wall_url: str,
                              cfg: Config) -> str:
    """Click en el contenedor bg-s4 que tiene la fecha; devuelve la URL."""
    if not raw_date:
        return ""
    try:
        _ensure_page_ok(page, wall_url, cfg)
        page.evaluate(
            """
            (rawDate) => {
                const spans = document.querySelectorAll('span.f5');
                for (const sp of spans) {
                    const text = (sp.textContent || '').trim().toLowerCase();
                    if (!text.includes(rawDate.toLowerCase())) continue;
                    let p = sp, bg4 = null;
                    while (p) {
                        if (p.classList && p.classList.contains('bg-s4')) {
                            bg4 = p;
                            if (p.classList.contains('displayed')) break;
                        }
                        p = p.parentElement;
                    }
                    if (bg4) { try { bg4.click(); } catch (e) {} return; }
                }
            }
            """,
            raw_date,
        )
        page.wait_for_timeout(3_000)
        for pattern, timeout in (("**/posts/**", 5_000), ("**/story.php**", 3_000)):
            try:
                page.wait_for_url(pattern, timeout=timeout)
            except Exception:
                pass
        page.wait_for_timeout(1_000)
        post_url = page.url
        if session.is_login_url(post_url):
            return "LOGIN_WALL"
        _back(page, wall_url, cfg)
        if post_url != current_url and any(k in post_url for k in LINK_HINTS):
            return post_url
        return ""
    except Exception:
        return ""


def _try_copy_link(page, raw_date: str, wall_url: str, cfg: Config) -> str:
    """Menú "Más opciones" -> "Copiar enlace" (interceptando el portapapeles)."""
    if not raw_date:
        return ""
    try:
        _ensure_page_ok(page, wall_url, cfg)
        menu = page.evaluate(
            """
            (rawDate) => {
                const raw = rawDate.toLowerCase();
                const spans = document.querySelectorAll('span.f5');
                for (const sp of spans) {
                    if (!(sp.textContent || '').trim().toLowerCase().includes(raw)) continue;
                    let container = sp.parentElement, depth = 0;
                    while (container && depth < 15) {
                        for (const btn of container.querySelectorAll('[role="button"]')) {
                            const label = (btn.getAttribute('aria-label') || '').toLowerCase();
                            if (label.includes('más opciones') || label.includes('more options')) {
                                return btn.getAttribute('data-action-id') || 'no-aid';
                            }
                        }
                        container = container.parentElement;
                        depth++;
                    }
                }
                return 'no-button';
            }
            """,
            raw_date,
        )
        if not menu or str(menu).startswith("no-"):
            return ""

        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
        page.click(f'[data-action-id="{menu}"]')
        page.wait_for_timeout(2_500)

        copy_id = page.evaluate(
            """
            () => {
                for (const btn of document.querySelectorAll('[role="button"]')) {
                    const label = (btn.getAttribute('aria-label') || '').toLowerCase();
                    if (label.includes('copiar enlace') || label.includes('copy link')) {
                        return btn.getAttribute('data-action-id') || 'no-aid';
                    }
                }
                return 'no-copy-button';
            }
            """
        )
        if not copy_id or str(copy_id).startswith("no-"):
            page.keyboard.press("Escape")
            return ""

        page.evaluate(
            """
            () => {
                window.__fbscraper_clip = '';
                if (navigator.clipboard && navigator.clipboard.writeText) {
                    const original = navigator.clipboard.writeText.bind(navigator.clipboard);
                    navigator.clipboard.writeText = function (text) {
                        window.__fbscraper_clip = text;
                        return original(text);
                    };
                }
                const originalExec = document.execCommand.bind(document);
                document.execCommand = function (cmd, ui, value) {
                    if (cmd === 'copy') {
                        const sel = window.getSelection().toString();
                        if (sel) window.__fbscraper_clip = sel;
                    }
                    return originalExec(cmd, ui, value);
                };
                document.addEventListener('copy', (e) => {
                    const text = window.getSelection().toString() ||
                        (e.clipboardData && e.clipboardData.getData('text/plain')) || '';
                    if (text) window.__fbscraper_clip = text;
                }, {capture: true});
            }
            """
        )
        page.click(f'[data-action-id="{copy_id}"]')
        page.wait_for_timeout(2_500)

        text = page.evaluate("() => window.__fbscraper_clip || ''")
        if not text:
            try:
                text = page.evaluate(
                    "async () => { try { return await navigator.clipboard.readText(); } "
                    "catch (e) { return ''; } }"
                )
            except Exception:
                text = ""
        page.keyboard.press("Escape")
        page.wait_for_timeout(500)

        if text and "facebook.com" in text:
            return clean_url(text)
        return ""
    except Exception:
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
        return ""


def find_post_url(page, post_date: str, raw_date: str, action_id: str,
                  wall_url: str, cfg: Config) -> str:
    """Resuelve el link permanente de un post con una cascada de estrategias.

    Devuelve la URL, ``""`` si no se encontró o ``"LOGIN_WALL"`` si Facebook
    pidió sesión al abrir la publicación.
    """
    try:
        _ensure_page_ok(page, wall_url, cfg)
        current_url = page.url

        # 1) sin click: buscar el href en el HTML
        try:
            href = extract_post_url_from_html(page.content(), post_date, raw_date)
            if href:
                return href
        except Exception:
            pass

        # 2) click en la fecha (elemento con tabindex=0 y aria-label)
        clicked = page.evaluate(
            """
            (dateTexts) => {
                const spans = document.querySelectorAll('span.f5');
                for (const sp of spans) {
                    const text = (sp.textContent || '').trim();
                    let matches = false;
                    for (const dt of dateTexts) {
                        if (text.startsWith(dt) || text.includes(dt)) { matches = true; break; }
                    }
                    if (!matches) continue;
                    let p = sp;
                    while (p) {
                        if (p.getAttribute && p.getAttribute('tabindex') === '0' &&
                            p.getAttribute('aria-label')) {
                            try { p.click(); return p.getAttribute('aria-label'); }
                            catch (e) { return null; }
                        }
                        p = p.parentElement;
                    }
                }
                return null;
            }
            """,
            date_text_candidates(post_date),
        )

        if clicked:
            page.wait_for_timeout(3_000)
            for pattern, timeout in (("**/posts/**", 5_000), ("**/story.php**", 3_000)):
                try:
                    page.wait_for_url(pattern, timeout=timeout)
                except Exception:
                    pass
            page.wait_for_timeout(1_000)
            post_url = page.url
            if session.is_login_url(post_url):
                return "LOGIN_WALL"
            if post_url != current_url and any(k in post_url for k in LINK_HINTS):
                _back(page, wall_url, cfg)
                return post_url
            _back(page, wall_url, cfg)

        # 3) click en el contenedor
        result = _try_click_container(page, action_id, current_url, wall_url, cfg)
        if result:
            return result

        # 4) click en el contenedor bg-s4 de la fecha
        result = _try_click_date_container(page, raw_date, current_url, wall_url, cfg)
        if result:
            return result

        # 5) menú "Copiar enlace"
        return _try_copy_link(page, raw_date, wall_url, cfg)

    except Exception:
        try:
            if session.is_login_url(page.url):
                return "LOGIN_WALL"
        except Exception:
            pass
        try:
            _back(page, wall_url, cfg)
        except Exception:
            pass
        return ""


# ============================================================ corrida
def scrape_page(context, page_url: str, page_name: str, cfg: Config, store,
                log=print) -> dict:
    """Scrapea una página completa y guarda las publicaciones nuevas.

    Devuelve un resumen ``{"page", "url", "found", "saved", "error"}``.
    """
    summary = {"page": page_name, "url": page_url, "found": 0, "saved": 0,
               "error": ""}
    page = None
    try:
        page = open_posts_page(context, page_url, cfg)
        if not page:
            summary["error"] = "no se pudo abrir la página"
            log(f"  [!] {page_name}: no se pudo abrir")
            return summary

        if session.is_wall(page.content()[:8000], page.url):
            summary["error"] = "login wall o checkpoint"
            log(f"  [!] {page_name}: Facebook pidió sesión (login wall/checkpoint)")
            return summary

        for _ in range(max(0, cfg.max_scrolls)):
            page.mouse.wheel(0, 2_400)
            page.wait_for_timeout(cfg.scroll_pause_ms)

        if cfg.max_scrolls:
            br.click_see_more(page)
            page.wait_for_timeout(1_500)

        html = page.content()
        posts = extract_posts_from_html(
            html,
            min_text_length=cfg.min_text_length,
            keep_all_images=cfg.keep_all_images,
        )
        summary["found"] = len(posts)
        log(f"  [+] {page_name}: {len(posts)} publicación(es) en el muro")

        if not posts:
            summary["error"] = "el HTML no trajo publicaciones"
            log(f"  [!] {page_name}: HTML sin publicaciones "
                f"(¿página privada, vacía o versión degradada?)")
            return summary

        skipped_in_a_row = 0
        for post in posts[: max(1, cfg.max_posts_per_page)]:
            record = {
                "page": page_name,
                "page_url": page_url,
                "kind": "post",
                "date": post["date"],
                "raw_date": post["raw_date"],
                "text": post["text"],
                "images": post["images"],
                "url": "",
                "post_id": "",
            }
            if store.has(record):
                skipped_in_a_row += 1
                if skipped_in_a_row >= 3:
                    log(f"  [=] {page_name}: 3 publicaciones ya guardadas; se corta")
                    break
                continue
            skipped_in_a_row = 0

            url = find_post_url(page, post["date"], post["raw_date"],
                                post.get("data_action_id", ""), page_url, cfg)
            if url == "LOGIN_WALL":
                log(f"  [!] {page_name}: login wall al abrir la publicación")
                summary["error"] = "login wall al abrir el post"
                break

            record["url"] = url or ""
            record["post_id"] = post_id_from_url(url or "")
            if store.add(record):
                summary["saved"] += 1
                log(f"    [{summary['saved']}] {post['date']} "
                    f"{'OK' if url else 'sin link'} {post['text'][:60]}")

            time.sleep(random.uniform(0.8, 2.2))

        return summary
    except Exception as exc:  # pragma: no cover - depende de la red/FB
        summary["error"] = f"{type(exc).__name__}: {exc}"
        log(f"  [!] {page_name}: {summary['error']}")
        return summary
    finally:
        if page:
            try:
                page.close()
            except Exception:
                pass
