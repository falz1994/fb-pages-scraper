"""Cliente HTTP para las páginas públicas de Facebook.

`curl_cffi` imita la huella TLS de Chrome, que es lo que hace que Facebook
devuelva el HTML completo sin pedir login. Si no está instalado, el fallback es
`urllib` con un User-Agent de navegador: funciona en muchos casos, pero Facebook
puede responder vacío o 403 — el error lo dice explícitamente.
"""

from __future__ import annotations

import gzip
import time
import urllib.error
import urllib.request
import zlib

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

try:  # transporte preferido
    from curl_cffi import requests as _curl_requests  # type: ignore

    HAS_CURL_CFFI = True
except Exception:  # pragma: no cover - dependencia opcional
    _curl_requests = None
    HAS_CURL_CFFI = False


class HttpResult:
    """Respuesta mínima: status + texto."""

    __slots__ = ("status", "text", "error")

    def __init__(self, status: int = 0, text: str = "", error: str = ""):
        self.status = status
        self.text = text
        self.error = error

    @property
    def ok(self) -> bool:
        return self.status == 200 and not self.error

    def __repr__(self) -> str:  # pragma: no cover - debug
        return f"HttpResult(status={self.status}, error={self.error!r}, len={len(self.text)})"


class Fetcher:
    """GET con reintentos para las páginas públicas de Marketplace."""

    def __init__(self, timeout: int = 40, locale: str = "es-ES",
                 retries: int = 2, backoff: float = 3.0):
        self.timeout = timeout
        self.locale = locale
        self.retries = max(1, retries)
        self.backoff = backoff
        self._headers = {
            "Accept-Language": f"{locale},es;q=0.9,en;q=0.6",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        }

    def get(self, url: str) -> HttpResult:
        last = HttpResult(error="sin_intentos")
        for attempt in range(self.retries):
            result = self._get_once(url)
            if result.ok:
                return result
            last = result
            # 429/5xx y errores de red valen un reintento; 404 no.
            if result.status in (404, 410):
                return result
            if attempt < self.retries - 1:
                time.sleep(self.backoff * (attempt + 1))
        return last

    def _get_once(self, url: str) -> HttpResult:
        if HAS_CURL_CFFI:
            try:
                response = _curl_requests.get(
                    url, impersonate="chrome", timeout=self.timeout,
                    headers=self._headers,
                )
                return HttpResult(status=int(response.status_code), text=response.text)
            except Exception as exc:  # pragma: no cover - red
                return HttpResult(error=f"{type(exc).__name__}: {exc}")

        request = urllib.request.Request(url, headers={"User-Agent": DEFAULT_UA, **self._headers})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read()
                encoding = (response.headers.get("Content-Encoding") or "").lower()
                if encoding == "gzip":
                    raw = gzip.decompress(raw)
                elif encoding == "deflate":
                    raw = zlib.decompress(raw)
                charset = response.headers.get_content_charset() or "utf-8"
                return HttpResult(status=response.status, text=raw.decode(charset, "replace"))
        except urllib.error.HTTPError as exc:
            return HttpResult(status=exc.code, error=f"http_{exc.code}")
        except Exception as exc:
            return HttpResult(error=f"{type(exc).__name__}: {exc}")


def explain_transport() -> str:
    """Texto para el log: qué transporte HTTP se está usando."""
    if HAS_CURL_CFFI:
        return "curl_cffi (huella TLS de Chrome)"
    return ("urllib (SIN curl_cffi: Facebook puede devolver vacío/403; "
            "instalá curl_cffi para que funcione bien)")
