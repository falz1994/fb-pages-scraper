"""fbscraper — publicaciones de páginas de Facebook y avisos de Marketplace.

Uso rápido::

    # páginas (necesita sesión desde cookies)
    python -m fbscraper login
    python -m fbscraper check --pages pages.txt
    python -m fbscraper scrape --pages pages.txt --download-images

    # marketplace (no necesita sesión)
    python -m fbscraper marketplace --cities ciudad-uno --queries toyota,nissan

El paquete está pensado para correr en un servidor sin interfaz (headless):
Playwright + Chromium para los muros, curl_cffi para Marketplace, cookies en
formato Netscape y salida JSONL/CSV.
"""

__version__ = "1.0.0"

__all__ = ["__version__"]
