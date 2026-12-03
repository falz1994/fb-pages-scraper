"""Cookies de Facebook (formato Netscape) y detección de muros de sesión.

Facebook devuelve tres cosas distintas cuando no hay sesión:

* **login wall** — ``/login`` o ``m_login_email`` en el HTML;
* **checkpoint** — "confirm you're human" (verificación anti-bot);
* **versión degradada** — la página carga pero sin publicaciones.

Las tres se detectan acá y se reportan por separado, porque el arreglo es
distinto: las dos primeras se resuelven con ``fbscraper login``, la tercera
suele ser rate-limit (hay que bajar el ritmo o usar proxy).
"""

from __future__ import annotations

import time
from pathlib import Path

COOKIE_MARKERS = ("c_user", "xs", "datr", "sb")

_WALL_TEXT = (
    "iniciar sesi", "inicia sesión", "iniciar sesión",
    "log in", "log into", "sign in",
    "confirm you're human", "confirm you are human",
    "verify you're human", "verifica que no eres un robot",
    "seguridad", "security check",
    "no está disponible", "isn't available", "contenido no disponible",
)


# --------------------------------------------------------------------- cookies
def read_netscape(path: str | Path) -> list[dict]:
    """Lee un ``cookies.txt`` Netscape y lo convierte al formato de Playwright."""
    p = Path(path).expanduser()
    if not p.is_file():
        return []
    cookies: list[dict] = []
    with open(p, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) < 7:
                continue
            domain, _flag, path_, secure, _expires, name, value = parts[:7]
            cookies.append({
                "name": name,
                "value": value,
                "domain": domain,
                "path": path_ or "/",
                "secure": secure.upper() == "TRUE",
                "httpOnly": False,
                "sameSite": "None",
            })
    return cookies


def write_netscape(cookies: list[dict], path: str | Path) -> int:
    """Guarda cookies en formato Netscape (compatible con curl/wget/Playwright)."""
    p = Path(path).expanduser()
    p.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Netscape HTTP Cookie File",
        "# Generado por fbscraper (https://curl.se/docs/http-cookies.html)",
        "",
    ]
    for c in cookies:
        domain = c.get("domain") or ".facebook.com"
        if not domain.startswith("."):
            domain = "." + domain
        secure = "TRUE" if c.get("secure") else "FALSE"
        expires = int(c.get("expires", -1) or -1)
        expires = str(expires) if expires >= 0 else "0"
        lines.append(
            f"{domain}\tTRUE\t{c.get('path', '/')}\t{secure}\t{expires}\t"
            f"{c.get('name', '')}\t{c.get('value', '')}"
        )
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        p.chmod(0o600)
    except OSError:
        pass
    return len(cookies)


def has_session_cookies(cookies: list[dict]) -> bool:
    """True si el jar trae la cookie de usuario (``c_user``)."""
    return any(c.get("name") == "c_user" for c in cookies)


def apply_cookies(context, path: str | Path) -> int:
    """Carga el jar en un contexto de Playwright. Devuelve cuántas cargó."""
    cookies = read_netscape(path)
    if cookies:
        context.add_cookies(cookies)
    return len(cookies)


# ------------------------------------------------------------------- muros
def is_login_url(url: str) -> bool:
    u = (url or "").lower()
    return "/login" in u or "m.facebook.com/?next" in u or "/checkpoint/" in u


def is_wall(html: str = "", url: str = "", title: str = "") -> bool:
    """True si la respuesta es un login wall o un checkpoint de Facebook."""
    u = (url or "").lower()
    if "/checkpoint/" in u:
        return True
    if "m_login_email" in (html or "") and "m_login_password" in (html or ""):
        return True
    text = ((title or "") + " " + (html or "")[:6000]).lower()
    return any(k in text for k in _WALL_TEXT)


def is_login_page(page) -> bool:
    """True si la pestaña actual está en el login o devolvió un muro."""
    try:
        if is_login_url(page.url):
            return True
        html = page.content()[:8000]
    except Exception:
        return False
    return is_wall(html, page.url)


def session_status(page) -> dict:
    """Estado de sesión de la pestaña actual: ``logged_in``, ``cookies``, etc."""
    try:
        cookies = page.context.cookies()
    except Exception:
        cookies = []
    names = {c.get("name") for c in cookies}
    try:
        body = page.inner_text("body")[:4000]
    except Exception:
        body = ""
    try:
        html = page.content()[:8000]
    except Exception:
        html = ""

    logged_in = bool(names & set(COOKIE_MARKERS)) and not is_wall(html, page.url)
    return {
        "url": page.url,
        "logged_in": logged_in,
        "cookies": sorted(n for n in names if n in COOKIE_MARKERS),
        "cookie_count": len(cookies),
        "wall": is_wall(html, page.url),
        "body_hint": body[:160].replace("\n", " "),
    }


def whoami(page) -> str:
    """Nombre de la cuenta logueada (si se puede leer del menú de perfil)."""
    for selector in (
        "div[aria-label*='Tu perfil']",
        "div[aria-label*='Your profile']",
        "a[href*='/me/'] span",
    ):
        try:
            loc = page.locator(selector).first
            if loc.count():
                text = (loc.get_attribute("aria-label") or loc.inner_text() or "").strip()
                if text:
                    return text
        except Exception:
            continue
    return ""


def wait_for_login(page, timeout_s: int = 300, poll_s: float = 2.0) -> bool:
    """Espera a que el usuario complete el login en la ventana abierta."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            status = session_status(page)
        except Exception:
            status = {}
        if status.get("logged_in"):
            return True
        page.wait_for_timeout(int(poll_s * 1000))
    return False
