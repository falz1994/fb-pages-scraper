"""Navegador Playwright: contextos móvil/escritorio y helpers de página."""

from __future__ import annotations

import random
import time

from .config import Config

try:  # opcional: endurece el navegador contra detección de bots
    from playwright_stealth import stealth_sync  # type: ignore

    HAS_STEALTH = True
except Exception:  # pragma: no cover - dependencia opcional
    HAS_STEALTH = False

    def stealth_sync(page):  # type: ignore
        return page


def launch(playwright, headless: bool = True, slow_mo: int = 0):
    """Lanza Chromium (el canal por defecto es el que instala ``playwright``)."""
    return playwright.chromium.launch(
        headless=headless,
        slow_mo=slow_mo,
        args=[
            "--disable-blink-features=AutomationControlled",
            "--no-first-run",
            "--no-default-browser-check",
        ],
    )


def proxy_config(cfg: Config) -> dict | None:
    """Config de proxy para Playwright, o ``None`` si no hay proxy."""
    if not (cfg.proxy_enabled and cfg.proxy):
        return None
    return {"server": cfg.proxy}


def new_context(browser, cfg: Config, mobile: bool | None = None):
    """Crea un contexto con emulación de iPhone (o desktop) y proxy opcional."""
    use_mobile = cfg.mobile if mobile is None else mobile
    common = {
        "locale": cfg.locale,
        "proxy": proxy_config(cfg),
        "permissions": ["clipboard-read", "clipboard-write"],
        "ignore_https_errors": True,
    }
    if cfg.timezone:
        common["timezone_id"] = cfg.timezone

    if use_mobile:
        ctx = browser.new_context(
            user_agent=cfg.user_agent,
            viewport={"width": 390, "height": 844},
            is_mobile=True,
            has_touch=True,
            device_scale_factor=3.0,
            **common,
        )
    else:
        ctx = browser.new_context(
            user_agent=cfg.desktop_user_agent,
            viewport={"width": 1366, "height": 768},
            **common,
        )
    ctx.set_default_timeout(cfg.navigation_timeout_ms)
    return ctx


def new_page(context):
    """Nueva pestaña con stealth si ``playwright-stealth`` está instalado."""
    page = context.new_page()
    if HAS_STEALTH:
        try:
            stealth_sync(page)
        except Exception:
            pass
    return page


def goto(page, url: str, cfg: Config, wait_until: str = "domcontentloaded") -> None:
    page.goto(url, wait_until=wait_until, timeout=cfg.navigation_timeout_ms)


def dismiss_popup(page) -> None:
    """Cierra diálogos de "iniciar sesión"/cookies y libera el scroll."""
    try:
        page.evaluate(
            """
            () => {
                document.querySelectorAll('[role="dialog"]').forEach(d => {
                    const btn = d.querySelector('[aria-label="Close"], [aria-label="Cerrar"]');
                    if (btn) btn.click();
                });
                document.body.style.overflow = 'auto';
            }
            """
        )
        page.wait_for_timeout(1_500)
    except Exception:
        pass


def click_see_more(page) -> int:
    """Expande los textos truncados ("Ver más" / "See more"). Devuelve clics."""
    try:
        clicked = page.evaluate(
            """
            () => {
                let c = 0;
                document.querySelectorAll('span').forEach(el => {
                    const t = (el.textContent || '').trim();
                    if (t.endsWith('See more') || t.endsWith('Ver más') || t.endsWith('Ver mas')) {
                        let target = el;
                        while (target && !target.hasAttribute('data-action-id')) {
                            target = target.parentElement;
                        }
                        (target || el).click();
                        c++;
                    }
                });
                return c;
            }
            """
        )
        page.wait_for_timeout(2_000)
        return int(clicked or 0)
    except Exception:
        return 0


def press_arrows(page, key: str = "ArrowUp", times: int = 5, wait_ms: int = 300) -> None:
    """Mueve el foco del feed con flechas (más suave que scrollTo)."""
    for _ in range(times):
        try:
            page.keyboard.press(key)
            page.wait_for_timeout(wait_ms)
        except Exception:
            return


def scroll(page, times: int = 8, pause_ms: int = 1_200) -> None:
    """Scroll incremental hasta el final de la página."""
    for _ in range(times):
        try:
            page.mouse.wheel(0, 2_400)
            page.wait_for_timeout(pause_ms)
        except Exception:
            return


def human_pause(bounds: tuple[float, float] | None = None) -> None:
    """Pausa aleatoria entre páginas (evita un ritmo de bot)."""
    lo, hi = bounds or (4.0, 9.0)
    time.sleep(random.uniform(max(0.0, lo), max(lo, hi)))
