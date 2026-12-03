# tools

Utilidades sueltas para mantener el scraper. No son parte del paquete: se
ejecutan con `python tools/<script>.py` desde la raíz del repo.

| Script | Para qué |
| --- | --- |
| `volcar_html.py <url>` | guarda el HTML de una página en `data/debug/` y dice cuántas publicaciones detecta el parser. **Primer paso cuando algo devuelve 0.** |
| `cookies_json_a_netscape.py <json> [salida]` | convierte cookies exportadas en JSON (extensión del navegador) al formato Netscape que usa el scraper. |

Ejemplos:

```bash
python tools/volcar_html.py https://www.facebook.com/mi-pagina --headed
python tools/cookies_json_a_netscape.py ~/Descargas/cookies.json cookies.txt
```
