"""Interfaz de línea de comandos de ``fbscraper``."""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from . import browser as br
from . import photos as photos_mod
from . import posts as posts_mod
from . import session
from .config import Config, Page, load_pages, page_from_url
from .download import download_records
from .http import Fetcher, explain_transport
from .marketplace import item_id_from_url, parse_item, run as run_marketplace
from .storage import ListingStore, PostStore, dedup_in_file

EXIT_OK = 0
EXIT_FAIL = 1
EXIT_CONFIG = 2
EXIT_SESSION = 3


# --------------------------------------------------------------------- util
class Logger:
    """Imprime y, si hay archivo, también escribe el log."""

    def __init__(self, log_file: str = ""):
        self._fh = None
        self._lock = threading.Lock()
        if log_file:
            Path(log_file).parent.mkdir(parents=True, exist_ok=True)
            self._fh = open(log_file, "a", encoding="utf-8")

    def __call__(self, message: str = "") -> None:
        with self._lock:
            print(message, flush=True)
            if self._fh:
                self._fh.write(message + "\n")
                self._fh.flush()

    def close(self) -> None:
        if self._fh:
            self._fh.close()


def mask_proxy(url: str) -> str:
    """Oculta usuario:clave de una URL de proxy antes de loguearla."""
    if not url or "@" not in url:
        return url
    scheme, _, rest = url.partition("://")
    _, _, host = rest.rpartition("@")
    return f"{scheme}://***@{host}" if scheme else f"***@{host}"


def page_display_name(page: Page) -> str:
    """Nombre visible de la página (``--name``, o el slug de la URL)."""
    if page.name:
        return page.name
    slug = page.url.rstrip("/").split("/")[-1]
    if slug.startswith("profile.php"):
        from urllib.parse import parse_qs, urlparse

        query = parse_qs(urlparse(page.url).query)
        return "perfil-" + (query.get("id", ["?"])[0])
    return slug or page.url


def _since_filter(records: list[dict], since: str) -> list[dict]:
    if not since:
        return records
    return [r for r in records if not r.get("date") or r["date"] >= since]


# ------------------------------------------------------------------- scrape
def cmd_scrape(args) -> int:
    try:
        cfg = Config.load(args.config, overrides={
            "headless": args.headless,
            "workers": args.workers,
            "use_cookies": not args.no_cookies,
            "proxy": args.proxy,
            "proxy_enabled": bool(args.proxy),
            "with_photos": args.with_photos,
            "download_images": args.download_images,
            "max_posts_per_page": args.limit,
            "max_scrolls": args.scrolls,
            "output_dir": args.output_dir,
            "cookies_file": args.cookies,
            "min_text_length": args.min_text,
        })
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"[!] Configuración: {exc}", file=sys.stderr)
        return EXIT_CONFIG

    pages: list[Page]
    if args.url:
        pages = [page_from_url(u) for u in args.url]
    else:
        try:
            pages = load_pages(cfg.pages_file)
        except FileNotFoundError as exc:
            print(f"[!] {exc}", file=sys.stderr)
            print("    Creá tu pages.txt a partir de examples/pages.example.txt", file=sys.stderr)
            return EXIT_CONFIG
    pages = [p for p in pages if p.url]
    if not pages:
        print("[!] No hay páginas para scrapear", file=sys.stderr)
        return EXIT_CONFIG

    log = Logger(args.log or str(Path(cfg.output_dir) / "run.log"))
    store = PostStore(cfg.output_dir)
    cookies_ok = Path(cfg.cookies_file).is_file()

    log("=" * 62)
    log("fbscraper — publicaciones de páginas de Facebook")
    log(f"páginas        : {len(pages)}")
    log(f"workers        : {cfg.workers}")
    log(f"cookies        : {cfg.cookies_file} {'(ok)' if cookies_ok else '(no existe)'}")
    log(f"salida         : {store.jsonl_path}")
    log(f"fotos          : {'sí' if cfg.with_photos else 'no'}")
    if cfg.proxy_enabled:
        log(f"proxy          : {mask_proxy(cfg.proxy)}")
    log("=" * 62)

    if not cookies_ok:
        log("[i] Sin cookies.txt: se intentará sin sesión. Si Facebook pide login, "
            "corré `python -m fbscraper login`.")

    started = time.time()
    results: list[dict] = []

    def _chunk_worker(chunk: list[Page]) -> list[dict]:
        from playwright.sync_api import sync_playwright

        out: list[dict] = []
        with sync_playwright() as playwright:
            browser = br.launch(playwright, headless=cfg.headless)
            try:
                for page_obj in chunk:
                    name = page_display_name(page_obj)
                    context = br.new_context(browser, cfg)
                    try:
                        if cfg.use_cookies and cookies_ok:
                            loaded = session.apply_cookies(context, cfg.cookies_file)
                            if loaded:
                                log(f"  [cookies] {loaded} cookies cargadas para {name}")
                        summary = posts_mod.scrape_page(context, page_obj.url, name, cfg, store, log)
                        if cfg.with_photos:
                            photo_summary = photos_mod.scrape_photos(
                                context, page_obj.url, name, cfg, store, log)
                            summary["photos_saved"] = photo_summary.get("saved", 0)
                            summary["photos_error"] = photo_summary.get("error", "")
                        out.append(summary)
                    finally:
                        try:
                            context.close()
                        except Exception:
                            pass
                    br.human_pause(cfg.delay_between_pages)
            finally:
                try:
                    browser.close()
                except Exception:
                    pass
        return out

    workers = max(1, min(cfg.workers, len(pages)))
    chunks = [pages[i::workers] for i in range(workers)]
    chunks = [c for c in chunks if c]

    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(_chunk_worker, chunk) for chunk in chunks]
            for future in as_completed(futures):
                try:
                    results.extend(future.result())
                except Exception as exc:  # pragma: no cover - defensivo
                    log(f"[!] worker caído: {type(exc).__name__}: {exc}")
    except KeyboardInterrupt:
        log("\n[!] Interrumpido por el usuario (lo guardado queda en disco)")

    ok = [r for r in results if not r["error"]]
    failed = [r for r in results if r["error"]]
    wall = [r for r in failed if "sesión" in r["error"] or "wall" in r["error"].lower()]

    csv_path = store.export_csv()
    if cfg.download_images and store.new_records:
        log("[imágenes] descargando las de esta corrida…")
        total, _errors = download_records(store.new_records, cfg.images_dir, log=log)
        log(f"[imágenes] {total} foto(s) guardadas en {cfg.images_dir}")

    elapsed = time.time() - started
    log("")
    log("-" * 62)
    log(f"Resumen: {len(ok)} página(s) OK, {len(failed)} con problemas "
        f"| {store.count_new} publicación(es) nuevas | {elapsed:.0f}s")
    for item in failed:
        log(f"  [!] {item['page']}: {item['error']}")
    log(f"JSONL: {store.jsonl_path}")
    log(f"CSV  : {csv_path}")
    log("-" * 62)
    log.close()

    if not results or (failed and not ok):
        if wall and not cookies_ok:
            return EXIT_SESSION
        return EXIT_FAIL
    return EXIT_OK


# -------------------------------------------------------------------- login
def cmd_login(args) -> int:
    from playwright.sync_api import sync_playwright

    cfg = Config.load(args.config, overrides={"headless": False})
    cookies_path = Path(args.cookies or cfg.cookies_file)

    print("Se va a abrir Chromium. Iniciá sesión en Facebook (incluido el 2FA).")
    print("Cuando ya no aparezca el login, las cookies se guardan solas.")
    print("")

    with sync_playwright() as playwright:
        try:
            browser = br.launch(playwright, headless=False)
        except Exception as exc:
            print(f"[!] No se pudo abrir el navegador: {type(exc).__name__}: {exc}",
                  file=sys.stderr)
            print("    En un servidor sin pantalla, exportá las cookies en tu máquina "
                  "y copiá cookies.txt (ver docs/COOKIES.md).", file=sys.stderr)
            return EXIT_FAIL

        context = br.new_context(browser, cfg, mobile=False)
        page = br.new_page(context)
        try:
            br.goto(page, "https://www.facebook.com/login", cfg)
        except Exception as exc:
            print(f"[!] No se pudo abrir Facebook: {exc}", file=sys.stderr)
            browser.close()
            return EXIT_FAIL

        deadline = time.time() + args.timeout
        logged = False
        while time.time() < deadline:
            page.wait_for_timeout(2_000)
            try:
                status = session.session_status(page)
            except Exception:
                status = {}
            if status.get("logged_in"):
                logged = True
                break

        if not logged:
            print("[!] No se detectó la sesión. Probá de nuevo con más tiempo "
                  "(--timeout 900).", file=sys.stderr)
            browser.close()
            return EXIT_FAIL

        page.wait_for_timeout(3_000)
        cookies = context.cookies()
        count = session.write_netscape(cookies, cookies_path)
        who = session.whoami(page)
        browser.close()

    print(f"[OK] {count} cookies guardadas en {cookies_path}"
          + (f" (cuenta: {who})" if who else ""))
    print("     Ahora: python -m fbscraper check")
    return EXIT_OK


# -------------------------------------------------------------------- check
def cmd_check(args) -> int:
    from playwright.sync_api import sync_playwright

    cfg = Config.load(args.config, overrides={"headless": True})
    pages: list[Page] = []
    if args.pages:
        pages = load_pages(args.pages)
    elif args.url:
        pages = [page_from_url(u) for u in args.url]

    cookies = session.read_netscape(cfg.cookies_file)
    print("Chequeo de sesión")
    print(f"  cookies.txt : {cfg.cookies_file} "
          f"({'existe, ' + str(len(cookies)) + ' cookies' if cookies else 'no existe'})")
    if cookies:
        names = {c.get("name") for c in cookies}
        print(f"  tiene c_user: {'sí' if 'c_user' in names else 'NO'}")
    print("")

    failures = 0
    with sync_playwright() as playwright:
        browser = br.launch(playwright, headless=True)
        context = br.new_context(browser, cfg, mobile=False)
        if cookies:
            session.apply_cookies(context, cfg.cookies_file)
        page = br.new_page(context)
        try:
            br.goto(page, "https://www.facebook.com/", cfg)
            page.wait_for_timeout(3_000)
            status = session.session_status(page)
            print(f"  facebook.com : {'sesión activa' if status['logged_in'] else 'SIN sesión'}"
                  f" | url={status['url'][:60]}")
            if not status["logged_in"]:
                failures += 1

            for page_obj in pages:
                name = page_display_name(page_obj)
                try:
                    br.goto(page, page_obj.url, cfg)
                    page.wait_for_timeout(4_000)
                    content = page.content()
                    wall = session.is_wall(content[:8000], page.url)
                    found = len(posts_mod.extract_posts_from_html(
                        content, min_text_length=cfg.min_text_length))
                    state = "MURO" if wall else f"{found} publicación(es)"
                    print(f"  {name:28s}: {state}")
                    if wall:
                        failures += 1
                except Exception as exc:
                    print(f"  {name:28s}: error {type(exc).__name__}")
                    failures += 1
        finally:
            browser.close()

    print("")
    if failures:
        print(f"[!] {failures} problema(s). Si es 'MURO'/'SIN sesión': python -m fbscraper login")
        return EXIT_SESSION
    print("[OK] Todo accesible")
    return EXIT_OK


# ------------------------------------------------------------------- export
def cmd_export(args) -> int:
    cfg = Config.load(args.config)
    output_dir = args.output_dir or cfg.output_dir
    store = PostStore(output_dir)
    if not store.jsonl_path.exists():
        print(f"[!] No existe {store.jsonl_path}", file=sys.stderr)
        return EXIT_FAIL

    records = list(store.iter_records())
    if args.since:
        records = _since_filter(records, args.since)

    dest = Path(args.csv) if args.csv else store.csv_path
    dest = store.export_csv(dest, records=records)
    print(f"[OK] {len(records)} registro(s) -> {dest}")
    return EXIT_OK


# -------------------------------------------------------------------- dedup
def cmd_dedup(args) -> int:
    cfg = Config.load(args.config)
    path = Path(args.output_dir or cfg.output_dir) / "posts.jsonl"
    if not path.exists():
        print(f"[!] No existe {path}", file=sys.stderr)
        return EXIT_FAIL
    removed = dedup_in_file(path)
    print(f"[OK] {removed} registro(s) duplicado(s) quitados de {path}")
    return EXIT_OK


# -------------------------------------------------------------- marketplace
def cmd_marketplace(args) -> int:
    try:
        cfg = Config.load(args.config, overrides={
            "marketplace_dir": args.marketplace_dir,
            "marketplace_category": args.category,
            "marketplace_timeout_s": args.timeout,
        })
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"[!] Configuración: {exc}", file=sys.stderr)
        return EXIT_CONFIG

    transport = explain_transport()

    # --- probe: una sola ficha (debug del parser) ---
    if args.probe:
        item_id = item_id_from_url(args.probe) or args.probe.strip()
        fetcher = Fetcher(timeout=cfg.marketplace_timeout_s, locale=cfg.locale)
        print(f"[marketplace] transporte: {transport}")
        print(f"[marketplace] ficha {item_id}…")
        response = fetcher.get(args.probe if args.probe.startswith("http")
                               else f"https://www.facebook.com/marketplace/item/{item_id}/")
        if not response.ok:
            print(f"[!] HTTP {response.status} {response.error}", file=sys.stderr)
            return EXIT_FAIL
        if args.html_out:
            Path(args.html_out).write_text(response.text, encoding="utf-8")
            print(f"[ok] HTML guardado en {args.html_out} ({len(response.text):,} bytes)")
        record = parse_item(response.text, item_id)
        if not record:
            print("[!] No se pudo parsear la ficha (¿aviso caído o layout nuevo?)",
                  file=sys.stderr)
            return EXIT_FAIL
        print(json.dumps(record, ensure_ascii=False, indent=2)[:4000])
        return EXIT_OK

    cities = _split(args.cities) or list(cfg.marketplace_cities)
    queries = _split(args.queries) or list(cfg.marketplace_queries)
    if not args.fetch_only and (not cities or not queries):
        print("[!] Faltan ciudades o búsquedas.", file=sys.stderr)
        print('    Ej: python -m fbscraper marketplace --cities "ciudad-uno,ciudad-dos" '
              '--queries "toyota,nissan,moto"', file=sys.stderr)
        print("    (o definí marketplace_cities / marketplace_queries en config.toml)",
              file=sys.stderr)
        return EXIT_CONFIG

    store = ListingStore(cfg.marketplace_dir)
    log = Logger(args.log or str(Path(cfg.marketplace_dir) / "run.log"))
    log("=" * 62)
    log("fbscraper — Marketplace")
    log(f"ciudades       : {', '.join(cities) or '(sin descubrimiento)'}")
    log(f"búsquedas      : {', '.join(queries) or '(sin descubrimiento)'}")
    log(f"categoría      : {cfg.marketplace_category}")
    log(f"transporte     : {transport}")
    log(f"salida         : {store.jsonl_path}")
    log(f"avisos previos : {len(store.ids())}")
    log("=" * 62)

    try:
        resumen = run_marketplace(
            cfg, cities, queries, store, log=log,
            category=cfg.marketplace_category,
            days=args.days or 0,
            limit=args.limit or 0,
            workers=args.workers or 6,
            refresh=args.refresh,
            download_images=args.download_images,
            discover=not args.fetch_only,
            fetch=not args.discover_only,
            force=args.force,
        )
    except KeyboardInterrupt:
        log("\n[!] Interrumpido (lo guardado queda en disco)")
        log.close()
        return 130

    log("-" * 62)
    log(f"Resumen: {resumen['combos']} combinación(es) · {resumen['candidatos']} candidato(s) "
        f"· {resumen['nuevos']} nuevo(s) · {resumen['fichas']} ficha(s) · "
        f"{resumen['errores']} error(es)")
    if resumen["descargadas"]:
        log(f"Imágenes descargadas: {resumen['descargadas']} -> {cfg.marketplace_images_dir}")
    if resumen["csv"]:
        log(f"CSV: {resumen['csv']}")
    log("-" * 62)
    log.close()

    if resumen["error"]:
        print(f"[!] {resumen['error']}", file=sys.stderr)
        return EXIT_FAIL
    return EXIT_OK if (resumen["fichas"] or resumen["candidatos"]) else EXIT_FAIL


def _split(value: str | None) -> list[str]:
    """Separa una lista separada por comas."""
    if not value:
        return []
    return [part.strip() for part in value.split(",") if part.strip()]


# -------------------------------------------------------------------- build
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fbscraper",
        description="Extrae publicaciones de páginas de Facebook y avisos de Marketplace.",
    )
    parser.add_argument("--config", help="archivo de configuración (.toml o .json)")
    sub = parser.add_subparsers(dest="command", required=True)

    # --- scrape ---
    scrape = sub.add_parser("scrape", help="extraer publicaciones")
    scrape.add_argument("--url", action="append", help="URL de una página (repetible)")
    scrape.add_argument("--pages", help="archivo pages.txt")
    scrape.add_argument("--out", "--output-dir", dest="output_dir", help="carpeta de salida")
    scrape.add_argument("--cookies", help="ruta del cookies.txt")
    scrape.add_argument("--no-cookies", action="store_true", help="no usar cookies.txt")
    scrape.add_argument("--limit", type=int, help="máximo de posts por página")
    scrape.add_argument("--scrolls", type=int, help="scrolls extra antes de parsear")
    scrape.add_argument("--min-text", type=int, help="largo mínimo del texto")
    scrape.add_argument("--workers", type=int, help="páginas en paralelo")
    scrape.add_argument("--proxy", help="proxy http(s)://user:pass@host:port")
    scrape.add_argument("--photos", "--with-photos", dest="with_photos", action="store_true",
                        help="incluir fotos de álbumes")
    scrape.add_argument("--download-images", action="store_true",
                        help="bajar las imágenes a disco")
    scrape.add_argument("--headed", dest="headless", action="store_false", default=None,
                        help="mostrar el navegador")
    scrape.add_argument("--log", help="archivo de log")
    scrape.set_defaults(func=cmd_scrape)

    # --- login ---
    login = sub.add_parser("login", help="abrir navegador y guardar cookies")
    login.add_argument("--cookies", help="dónde guardar el cookies.txt")
    login.add_argument("--timeout", type=int, default=420, help="segundos de espera")
    login.set_defaults(func=cmd_login)

    # --- check ---
    check = sub.add_parser("check", help="verificar sesión y acceso a páginas")
    check.add_argument("--pages", help="archivo pages.txt")
    check.add_argument("--url", action="append", help="URL de una página (repetible)")
    check.set_defaults(func=cmd_check)

    # --- export ---
    export = sub.add_parser("export", help="regenerar el CSV desde el JSONL")
    export.add_argument("--csv", help="ruta del CSV de salida")
    export.add_argument("--out", "--output-dir", dest="output_dir")
    export.add_argument("--since", help="solo fechas >= YYYY-MM-DD")
    export.set_defaults(func=cmd_export)

    # --- marketplace ---
    mp = sub.add_parser("marketplace", help="extraer avisos de Facebook Marketplace")
    mp.add_argument("--cities", help='ciudades separadas por comas (slug de la URL): '
                                     '"ciudad-uno,ciudad-dos"')
    mp.add_argument("--queries", help='búsquedas separadas por comas: "toyota,nissan,moto"')
    mp.add_argument("--category", help="categoría de Marketplace (por defecto vehicles)")
    mp.add_argument("--days", type=float, help="solo avisos publicados en los últimos N días")
    mp.add_argument("--limit", type=int, help="máximo de fichas a bajar")
    mp.add_argument("--workers", type=int, help="hilos en paralelo (por defecto 6)")
    mp.add_argument("--refresh", action="store_true",
                    help="volver a bajar avisos ya guardados (precio/estado)")
    mp.add_argument("--force", action="store_true",
                    help="re-correr combinaciones ciudad×búsqueda ya hechas")
    mp.add_argument("--discover-only", action="store_true", help="solo grilla")
    mp.add_argument("--fetch-only", action="store_true", help="solo fichas de lo ya descubierto")
    mp.add_argument("--download-images", action="store_true", help="bajar las fotos")
    mp.add_argument("--probe", help="URL o id de un aviso (debug del parser)")
    mp.add_argument("--html-out", help="con --probe, guardar el HTML en ese archivo")
    mp.add_argument("--timeout", type=int, help="timeout HTTP en segundos")
    mp.add_argument("--out", "--output-dir", dest="marketplace_dir",
                    help="carpeta de salida del marketplace")
    mp.add_argument("--log", help="archivo de log")
    mp.set_defaults(func=cmd_marketplace)

    # --- dedup ---
    dedup = sub.add_parser("dedup", help="quitar duplicados del JSONL")
    dedup.add_argument("--out", "--output-dir", dest="output_dir")
    dedup.set_defaults(func=cmd_dedup)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        print("\n[!] Interrumpido", file=sys.stderr)
        return 130
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"[!] {exc}", file=sys.stderr)
        return EXIT_CONFIG
