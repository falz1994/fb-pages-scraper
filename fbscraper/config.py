"""Configuración del scraper: TOML (Python 3.11+) o JSON, más `pages.txt`."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, fields
from pathlib import Path

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python < 3.11
    tomllib = None

DEFAULT_PAGES_FILE = "pages.txt"
DEFAULT_COOKIES_FILE = "cookies.txt"
DEFAULT_OUTPUT_DIR = "data"

_UA_MOBILE = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) "
    "Version/17.0 Mobile/15E148 Safari/604.1"
)
_UA_DESKTOP = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


@dataclass
class Page:
    """Una página de Facebook a scrapear."""

    url: str
    name: str = ""


@dataclass
class Config:
    """Parámetros de una corrida. Todos tienen default razonable."""

    # --- archivos ---
    pages_file: str = DEFAULT_PAGES_FILE
    cookies_file: str = DEFAULT_COOKIES_FILE
    output_dir: str = DEFAULT_OUTPUT_DIR
    images_dir: str = ""
    config_dir: str = "."

    # --- navegador ---
    headless: bool = True
    workers: int = 2
    locale: str = "es-ES"
    timezone: str = ""  # vacío = zona del sistema
    user_agent: str = _UA_MOBILE
    desktop_user_agent: str = _UA_DESKTOP
    mobile: bool = True
    navigation_timeout_ms: int = 60_000
    page_wait_ms: int = 5_000
    stealth: bool = True

    # --- scraping ---
    max_posts_per_page: int = 40
    max_scrolls: int = 12
    scroll_pause_ms: int = 1_200
    delay_between_pages: tuple[float, float] = (4.0, 9.0)
    min_text_length: int = 6
    keep_all_images: bool = True
    with_photos: bool = False
    max_photos_per_page: int = 60

    # --- sesión / red ---
    use_cookies: bool = True
    proxy: str = ""
    proxy_enabled: bool = False
    download_images: bool = False

    # --- marketplace ---
    marketplace_dir: str = ""
    marketplace_images_dir: str = ""
    marketplace_timeout_s: int = 40
    marketplace_category: str = "vehicles"
    marketplace_cities: list[str] = field(default_factory=list)
    marketplace_queries: list[str] = field(default_factory=list)

    # --- salida ---
    log_file: str = ""

    extras: dict = field(default_factory=dict)

    # ------------------------------------------------------------------ helpers
    @classmethod
    def load(cls, path: str | os.PathLike | None = None, overrides: dict | None = None) -> "Config":
        """Carga un TOML/JSON y aplica ``overrides`` (argumentos de CLI)."""
        data: dict = {}
        cfg_dir = Path(".")

        if path:
            p = Path(path).expanduser()
            if not p.is_file():
                raise FileNotFoundError(f"No existe el archivo de configuración: {p}")
            cfg_dir = p.parent
            data = _read_config_file(p)

        known = {f.name for f in fields(cls)}
        clean = {k: v for k, v in data.items() if k in known}
        extras = {k: v for k, v in data.items() if k not in known}

        if "delay_between_pages" in clean:
            clean["delay_between_pages"] = tuple(clean["delay_between_pages"])

        cfg = cls(**clean)
        cfg.extras = extras
        cfg.config_dir = str(cfg_dir)
        if overrides:
            for key, value in overrides.items():
                if value is not None and hasattr(cfg, key):
                    setattr(cfg, key, value)

        cfg._apply_env()
        # Rutas relativas al archivo de configuración
        cfg.pages_file = str(cfg.resolve(cfg.pages_file))
        cfg.cookies_file = str(cfg.resolve(cfg.cookies_file))
        cfg.output_dir = str(cfg.resolve(cfg.output_dir))
        if cfg.images_dir:
            cfg.images_dir = str(cfg.resolve(cfg.images_dir))
        else:
            cfg.images_dir = str(Path(cfg.output_dir) / "images")

        if cfg.marketplace_dir:
            cfg.marketplace_dir = str(cfg.resolve(cfg.marketplace_dir))
        else:
            cfg.marketplace_dir = str(Path(cfg.output_dir) / "marketplace")
        if cfg.marketplace_images_dir:
            cfg.marketplace_images_dir = str(cfg.resolve(cfg.marketplace_images_dir))
        else:
            cfg.marketplace_images_dir = str(Path(cfg.marketplace_dir) / "images")
        return cfg

    def _apply_env(self) -> None:
        """Variables de entorno con prioridad sobre el archivo."""
        env = os.environ
        if "FB_COOKIES_FILE" in env:
            self.cookies_file = env["FB_COOKIES_FILE"]
        if "FB_PROXY" in env:
            self.proxy = env["FB_PROXY"]
            self.proxy_enabled = bool(env["FB_PROXY"].strip())
        if "FB_HEADLESS" in env:
            self.headless = env["FB_HEADLESS"].strip().lower() not in ("0", "false", "no")
        if "FB_WORKERS" in env and env["FB_WORKERS"].strip().isdigit():
            self.workers = max(1, int(env["FB_WORKERS"]))

    def resolve(self, path: str) -> Path:
        """Resuelve una ruta relativa contra el directorio del config."""
        p = Path(path).expanduser()
        if p.is_absolute():
            return p
        return (Path(self.config_dir) / p).resolve()


def _read_config_file(path: Path) -> dict:
    suffix = path.suffix.lower()
    text = path.read_text(encoding="utf-8")
    if suffix in (".toml",):
        if tomllib is None:
            raise RuntimeError(
                "TOML necesita Python 3.11+ (tomllib). Usá un config JSON o actualizá Python."
            )
        try:
            data = tomllib.loads(text)
        except tomllib.TOMLDecodeError as exc:  # type: ignore[attr-defined]
            raise ValueError(f"TOML inválido en {path}: {exc}") from exc
    elif suffix in (".json",):
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"JSON inválido en {path}: línea {exc.lineno}, columna {exc.colno} ({exc.msg})"
            ) from exc
    else:
        raise ValueError(f"Formato de configuración no soportado: {path.suffix} (usá .toml o .json)")

    # Aplanar secciones: [general] pages_file = ... -> pages_file = ...
    flat: dict = {}
    for key, value in data.items():
        if isinstance(value, dict) and key not in ("extras",):
            flat.update(value)
        else:
            flat[key] = value
    return flat


def load_pages(path: str | os.PathLike) -> list[Page]:
    """Lee `pages.txt`: una URL por línea, con nombre opcional tras un tab.

    Formato aceptado::

        # comentario
        https://www.facebook.com/mi-pagina
        https://www.facebook.com/otra-pagina<TAB>Nombre visible
        https://www.facebook.com/tercera  |  Nombre alternativo
    """
    p = Path(path).expanduser()
    if not p.is_file():
        raise FileNotFoundError(f"No existe la lista de páginas: {p}")

    pages: list[Page] = []
    seen: set[str] = set()
    for raw in p.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        name = ""
        if "\t" in line:
            line, name = line.split("\t", 1)
        elif " | " in line:
            line, name = line.split(" | ", 1)
        url = normalize_page_url(line)
        if not url or url in seen:
            continue
        seen.add(url)
        pages.append(Page(url=url, name=name.strip()))
    return pages


def normalize_page_url(url: str) -> str:
    """Normaliza la URL de una página y descarta lo que no apunta a una página."""
    url = (url or "").strip()
    if not url:
        return ""
    if not url.startswith("http"):
        if "facebook.com" in url:
            url = "https://" + url.lstrip("/")
        else:
            url = "https://www.facebook.com/" + url.lstrip("/")
    if "facebook.com" not in url:
        return ""
    url = url.replace("://facebook.com", "://www.facebook.com") \
             .replace("://m.facebook.com", "://www.facebook.com") \
             .replace("://web.facebook.com", "://www.facebook.com")

    # Quitar parámetros de tracking (?locale=..., ?ref=...) salvo el id del perfil
    base, _, query = url.partition("?")
    base = base.split("#")[0].rstrip("/")
    keep = [pair for pair in query.split("&") if pair.startswith("id=")]
    return base + ("?" + "&".join(keep) if keep else "")


def page_from_url(url: str) -> Page:
    """Crea un :class:`Page` a partir de una URL suelta de la CLI."""
    return Page(url=normalize_page_url(url))
