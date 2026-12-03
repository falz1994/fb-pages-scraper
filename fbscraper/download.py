"""Descarga de las imágenes de las publicaciones a disco (opcional).

Las URLs de ``scontent`` de Facebook caducan (el parámetro ``oe=`` vence a los
pocos días) y además están atadas al navegador. Por eso, si las imágenes se van
a usar después, conviene bajarlas en la misma corrida con ``--download-images``.
"""

from __future__ import annotations

import hashlib
import urllib.request
from pathlib import Path

USER_AGENT = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)


def _filename(url: str, index: int) -> str:
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
    return f"{index:02d}_{digest}.jpg"


def download_post_images(record: dict, images_dir: str | Path, per_post: int = 6,
                         timeout: int = 25) -> list[str]:
    """Descarga hasta ``per_post`` imágenes del registro. Devuelve las rutas."""
    urls = (record.get("images") or [])[:per_post]
    if not urls:
        return []

    page_slug = (record.get("page") or "pagina").strip().replace(" ", "_")
    page_slug = "".join(ch for ch in page_slug if ch.isalnum() or ch in "_-") or "pagina"
    date = record.get("date") or "sin-fecha"
    base = Path(images_dir) / page_slug / date
    base.mkdir(parents=True, exist_ok=True)

    saved: list[str] = []
    for index, url in enumerate(urls, 1):
        dest = base / _filename(url, index)
        if dest.exists():
            saved.append(str(dest))
            continue
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                if response.status != 200:
                    continue
                data = response.read()
            if len(data) < 1024:  # placeholder o error de FB
                continue
            dest.write_bytes(data)
            saved.append(str(dest))
        except Exception:
            continue
    return saved


def download_records(records, images_dir: str | Path, per_post: int = 6,
                     log=print) -> tuple[int, list[str]]:
    """Descarga imágenes de una lista de registros. Devuelve (n_fotos, errores)."""
    total, errors = 0, []
    for record in records:
        paths = download_post_images(record, images_dir, per_post=per_post)
        total += len(paths)
        if not paths and record.get("images"):
            errors.append(record.get("url") or record.get("images")[0])
    if errors:
        log(f"  [!] {len(errors)} publicación(es) sin imagen descargable")
    return total, errors
