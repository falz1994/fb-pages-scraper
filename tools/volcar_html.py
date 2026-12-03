#!/usr/bin/env python3
"""Guarda el HTML de una página de Facebook para diagnosticar el layout.

Cuando el scraper devuelve 0 publicaciones, lo primero es mirar el HTML real:

    python tools/volcar_html.py https://www.facebook.com/mi-pagina
    # -> data/debug/mi-pagina.html

Después, sobre ese archivo:

    grep -c 'data-tracking-duration-id' data/debug/mi-pagina.html
    grep -o 'class="[^"]*bg-s[0-9]*[^"]*"' data/debug/mi-pagina.html | sort | uniq -c | sort -rn | head

El script imprime además cuántas publicaciones detecta el parser, con lo que se
ve en un solo paso si el problema es el layout o la sesión.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fbscraper import browser as br  # noqa: E402
from fbscraper import posts as posts_mod  # noqa: E402
from fbscraper import session  # noqa: E402
from fbscraper.config import Config, page_from_url  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Volcar el HTML de una página de Facebook")
    parser.add_argument("url", help="URL de la página")
    parser.add_argument("--out", help="archivo de salida (por defecto data/debug/<slug>.html)")
    parser.add_argument("--headed", action="store_true", help="mostrar el navegador")
    parser.add_argument("--cookies", help="cookies.txt a usar")
    parser.add_argument("--config", help="config.toml")
    args = parser.parse_args()

    cfg = Config.load(args.config, overrides={
        "headless": not args.headed,
        "cookies_file": args.cookies,
    })
    page_obj = page_from_url(args.url)
    if not page_obj.url:
        print("[!] La URL no parece de Facebook", file=sys.stderr)
        return 2

    slug = page_obj.url.rstrip("/").split("/")[-1].split("?")[0] or "pagina"
    out = Path(args.out) if args.out else Path(cfg.output_dir) / "debug" / f"{slug}.html"
    out.parent.mkdir(parents=True, exist_ok=True)

    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = br.launch(playwright, headless=cfg.headless)
        context = br.new_context(browser, cfg)
        if cfg.use_cookies:
            loaded = session.apply_cookies(context, cfg.cookies_file)
            print(f"[cookies] {loaded} cargadas de {cfg.cookies_file}")
        page = br.new_page(context)
        br.goto(page, page_obj.url, cfg)
        page.wait_for_timeout(cfg.page_wait_ms)
        br.dismiss_popup(page)
        page.wait_for_timeout(1_500)

        html = page.content()
        title = page.title()
        url_final = page.url
        estado = session.session_status(page)
        browser.close()

    out.write_text(html, encoding="utf-8")

    encontrados = posts_mod.extract_posts_from_html(html, min_text_length=cfg.min_text_length)
    print(f"[ok] HTML guardado en {out} ({len(html):,} bytes)")
    print(f"     url final : {url_final}")
    print(f"     título    : {title[:70]}")
    print(f"     sesión    : {'activa' if estado['logged_in'] else 'sin sesión'}"
          f" | muro={'sí' if estado['wall'] else 'no'}")
    print(f"     muro      : {len(encontrados)} publicación(es) detectadas")
    if not encontrados:
        print("     -> si el HTML sí tiene publicaciones, actualizá los selectores de posts.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
