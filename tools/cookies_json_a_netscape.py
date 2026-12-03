#!/usr/bin/env python3
"""Convierte cookies exportadas en JSON (extensión del navegador) a Netscape.

Las extensiones tipo *Cookie-Editor* / *EditThisCookie* exportan una lista JSON:

    [{"domain": ".facebook.com", "name": "c_user", "value": "123", ...}, ...]

El scraper espera el formato Netscape (siete campos separados por TAB):

    python tools/cookies_json_a_netscape.py cookies.json cookies.txt
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fbscraper.session import write_netscape  # noqa: E402


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2

    src = Path(sys.argv[1]).expanduser()
    dest = Path(sys.argv[2]).expanduser() if len(sys.argv) > 2 else Path("cookies.txt")
    if not src.is_file():
        print(f"[!] No existe {src}", file=sys.stderr)
        return 2

    data = json.loads(src.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("cookies", [])

    cookies = []
    for item in data:
        domain = item.get("domain") or ".facebook.com"
        if "facebook" not in domain:
            continue
        cookies.append({
            "name": item.get("name", ""),
            "value": item.get("value", ""),
            "domain": domain,
            "path": item.get("path", "/"),
            "secure": bool(item.get("secure", True)),
            "httpOnly": bool(item.get("httpOnly", False)),
            "expires": item.get("expirationDate") or item.get("expires") or -1,
        })

    if not cookies:
        print("[!] No se encontraron cookies de facebook.com en el JSON", file=sys.stderr)
        return 1

    count = write_netscape(cookies, dest)
    tiene_cuser = any(c["name"] == "c_user" for c in cookies)
    print(f"[OK] {count} cookies -> {dest}")
    print(f"     c_user: {'sí' if tiene_cuser else 'NO (el export está incompleto)'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
