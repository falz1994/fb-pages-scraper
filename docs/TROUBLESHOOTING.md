# Solución de problemas

Ordenado por síntoma. Empezá por `python -m fbscraper check`, que descarta la
mitad de los casos.

---

## Marketplace devuelve 0 avisos

Casi siempre es una de estas tres:

1. **Falta `curl_cffi`** (`pip install curl_cffi`): sin él Facebook devuelve la
   grilla vacía. El log lo dice en la línea `transporte:`.
2. **El slug de la ciudad no resuelve al país correcto** (Facebook puede
   devolver una ciudad homónima de otro país). Probá abrir
   `https://www.facebook.com/marketplace/<ciudad>/vehicles` a mano y mirar
   2-3 fichas.
3. **HTTP 429**: bajá `--workers` y esperá unas horas.

Detalle completo: [`MARKETPLACE.md`](MARKETPLACE.md).

## No extrae nada (0 publicaciones en todas las páginas)

| Causa probable | Cómo confirmarla | Arreglo |
| --- | --- | --- |
| Sesión caducada | `check` dice `MURO` / `SIN sesión` | `python -m fbscraper login` |
| Checkpoint anti-bot | la página dice "confirm you're human" | resolver la verificación en un navegador normal y volver a exportar cookies |
| Rate limit / versión degradada | `check` dice `N publicación(es)` pero `scrape` obtiene 0, o al revés | esperar unas horas, `workers = 1`, pausas más largas, proxy residencial |
| Cambió el layout | `tools/volcar_html.py` muestra el muro pero no aparecen `data-tracking-duration-id` | actualizar selectores en `posts.py` (ver `docs/COMO_FUNCIONA.md` §7) |
| Chromium no instalado | error `Executable doesn't exist at ...` | `playwright install chromium` |

## Solo una página devuelve 0

- **La página no tiene publicaciones recientes** o son solo videos/reels
  (el scraper exige imagen estática + fecha).
- **Cambió el nombre de usuario** de la página (vanity): la URL vieja redirige al
  feed. Verificá abriéndola a mano.
- **Página privada / restringida**: necesita sesión de una cuenta que la pueda
  ver.

## `no se pudo abrir la página`

Los 3 intentos de apertura fallaron (timeout de 60 s, error de red o login wall
que no se resolvió). Probá:

```bash
python -m fbscraper scrape --url https://www.facebook.com/tu-pagina --headed --workers 1
```

y mirá qué muestra el navegador. Si es un muro, es sesión; si es un error de red,
es proxy/DNS.

## Errores de Playwright

```
playwright._impl._errors.Error: Executable doesn't exist at
/root/.cache/ms-playwright/chromium-XXXX/chrome-linux/chrome
```

→ `playwright install chromium`

```
error while loading shared libraries: libgbm.so.1
```

→ `playwright install-deps chromium` (Debian/Ubuntu, con sudo) o instalá las
librerías que pida `ldd`.

**Servidor sin pantalla**: el scraper ya corre headless. `login` sí necesita
pantalla: hacelo en tu máquina y copiá `cookies.txt` al servidor (o usá
`ssh -X`, X11 forwarding).

## El proceso tarda mucho

Normal: cada página son ~10-60 s (abrir + parsear + resolver links). Con
`workers = 2` y 20 páginas, contá 15-25 minutos.

Si se cuelga en una página concreta: hay un `navigation_timeout_ms` de 60 s por
`goto`, pero los `wait_for_timeout` fijos suman. Bajá `max_scrolls` y
`max_posts_per_page`.

## La fecha no es la correcta

- **Publicaciones viejas con año actual**: Facebook muestra "24 nov" sin año
  cuando el post es del año en curso *o* del anterior. El scraper asume el año en
  curso (no hay forma de saberlo desde el muro). Con `date` + `raw_date` podés
  corregirlo después.
- **"hace 3 h"** → se guarda la fecha de hoy (es lo que dice Facebook).
- **Fechas futuras**: se descartan a propósito. Si el caption dice "este viernes
  13" y la fecha real es otra, el post puede quedar sin fecha y no guardarse.
  Es el precio de no fechar publicaciones en el futuro.
- **Nunca se guarda un post sin fecha**: sin fecha no hay dedup posible.

## Las imágenes ya no cargan (403)

Las URLs de `scontent` caducan (parámetro `oe=`, ~4 días) y están atadas al
navegador. Si vas a usar las imágenes después:

```bash
python -m fbscraper scrape --pages pages.txt --download-images
```

Se bajan en la misma corrida a `data/images/<pagina>/<fecha>/`.

## Duplicados

El dedup cubre `(página, fecha, texto, primera imagen)`. Duplicados pueden
aparecer si:

- la misma publicación sale dos veces en el muro con imágenes distintas (Facebook
  reordena el feed): se guardan ambas a propósito;
- cambiaste `pages.txt` y la misma página entra por dos URLs distintas
  (`facebook.com/pagina` y `facebook.com/profile.php?id=...`): deduplicá por
  `page_url` antes de analizar;
- corrés dos procesos a la vez: usá un `flock`/`pgrep` (ver README §cron).

Limpieza manual: `python -m fbscraper dedup`.

## El CSV se ve roto en Excel

El CSV se escribe con BOM (`utf-8-sig`), así Excel respeta los acentos. Si igual
se ve mal: importar como UTF-8 y elegir `;` como separador (las imágenes van
separadas por `;`).

## Proxy

```
[!] net::ERR_TUNNEL_CONNECTION_FAILED
```

- Verificá credenciales y que el proxy acepte HTTPS (`CONNECT`).
- Probá sin proxy (`--proxy ""` / `proxy_enabled = false`) para descartarlo.
- Un proxy que cambia de IP en cada request rompe la sesión de Facebook: usá uno
  **sticky** (misma IP por sesión).

## “Me bloquearon la cuenta”

No hay magia: el bloqueo se resuelve en la cuenta (verificación, cambio de
contraseña, esperar). Para la próxima:

1. cuenta dedicada, sin datos personales;
2. una corrida diaria, `workers = 1`;
3. pausas largas entre páginas (`delay_between_pages = [8, 20]`);
4. misma IP siempre;
5. si aparece un checkpoint, **parar** ese día.

## Logs

Cada corrida escribe `data/run.log`. Para más detalle:

```bash
python -m fbscraper scrape --headed --workers 1 --url https://www.facebook.com/tu-pagina
```

`tools/volcar_html.py <url>` guarda el HTML de una página en `data/debug/`, que
es lo que se necesita para diagnosticar un cambio de layout.
