# fb-pages-scraper

Extrae **publicaciones de páginas de Facebook** y **avisos de Marketplace**,
y los guarda en JSONL + CSV. Corre headless en un servidor, usa cookies de
sesión solo cuando hace falta y es incremental: si lo cortás, la próxima
corrida retoma sin duplicar.

```
PÁGINAS
pages.txt ──► Playwright (Facebook móvil) ──► parser ──► data/posts.jsonl ──► data/posts.csv

MARKETPLACE
ciudades × búsquedas ──► grilla pública ──► fichas ──► data/marketplace/marketplace.jsonl
```

- **Solo lectura**: no publica, no comenta, no da "me gusta", no contacta
  vendedores, no manda mensajes.
- **Sin dependencias de servicios**: ni base de datos, ni API keys, ni LLM.
- **Selectores del Facebook móvil**, que es el que sirve HTML más simple y estable.
- **Marketplace no necesita sesión**: la grilla y la ficha pública traen todo
  (precio, fotos, condición, ubicación, estado). Ver [`docs/MARKETPLACE.md`](docs/MARKETPLACE.md).

> ⚠️ **Uso responsable.** Scrapear Facebook va contra sus Términos de Servicio y
> puede hacer que la cuenta usada reciba un bloqueo temporal. Usá una cuenta
> dedicada, bajá el ritmo (`workers = 1`, pausas largas), scrapeá solo páginas
> públicas o de tu propiedad, y respetá la ley de datos de tu país. Este código
> se entrega como herramienta técnica, sin garantías: vos sos responsable de
> cómo lo usás.

---

## 1. Instalación

Necesitás **Python 3.11+** y Chromium.

```bash
git clone <tu-repo> fb-pages-scraper
cd fb-pages-scraper

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium          # baja el navegador (~150 MB)
```

En un servidor Linux sin entorno gráfico puede faltar alguna librería del
sistema:

```bash
playwright install-deps chromium     # Debian/Ubuntu, pide sudo
```

Opcional: `pip install playwright-stealth` endurece el navegador contra la
detección de bots (el código lo usa solo si está instalado).

## 2. Configurar

```bash
cp config.example.toml config.toml
cp examples/pages.example.txt pages.txt
nano pages.txt        # poné tus páginas, una por línea
```

`pages.txt` acepta comentarios, y un nombre visible opcional separado por TAB:

```
# página propia
https://www.facebook.com/mi-pagina
https://www.facebook.com/otra-pagina	Nombre para el CSV
```

## 3. Iniciar sesión (una vez, y cuando caduque)

```bash
python -m fbscraper login
```

Se abre un Chromium visible: iniciás sesión (incluido el 2FA) y las cookies se
guardan solas en `cookies.txt`. **Ese archivo es una credencial**: está en
`.gitignore`, no se comparte y no se sube nunca.

Sin cookies también funciona, pero Facebook sirve menos publicaciones y castiga
más rápido el ritmo.

## 4. Verificar antes de scrapear

```bash
python -m fbscraper check --pages pages.txt
```

```
  facebook.com   : sesión activa | url=https://www.facebook.com/
  mi-pagina      : 12 publicación(es)
  otra-pagina    : MURO
```

- `MURO` → la sesión caducó o Facebook pidió verificación: corré `login` de nuevo.
- `0 publicación(es)` → puede ser una página vacía, una versión degradada
  (rate limit) o un cambio de layout. Probá con `--headed` para verlo en vivo.

## 5. Scrapear

```bash
python -m fbscraper scrape --pages pages.txt --download-images
```

```
==============================================================
fbscraper — publicaciones de páginas de Facebook
páginas        : 3
workers        : 2
cookies        : cookies.txt (ok)
salida         : .../data/posts.jsonl
==============================================================
  [+] mi-pagina: 12 publicación(es) en el muro
    [1] 2026-11-30 Publicación de ejemplo con laptops nuevas
    [2] 2026-11-28 sin link Otra publicación
...
Resumen: 3 página(s) OK, 0 con problemas | 27 publicación(es) nuevas | 214s
```

Salida en `data/`:

| Archivo | Contenido |
| --- | --- |
| `posts.jsonl` | **fuente de verdad**: un JSON por publicación, se agrega a medida que se extrae |
| `posts.csv` | misma información en CSV (`;` separa las imágenes) |
| `run.log` | log de la corrida |
| `images/` | imágenes descargadas (con `--download-images`) |

### Campos del registro

| Campo | Ejemplo | Notas |
| --- | --- | --- |
| `page` | `Nombre de la página` | del `pages.txt` o del slug de la URL |
| `page_url` | `https://www.facebook.com/mi-pagina` | |
| `kind` | `post` / `photo` | `photo` solo con `--photos` |
| `post_id` | `1234567890` | vacío si no se pudo resolver el link |
| `url` | `.../posts/1234567890` | link permanente (sin parámetros de tracking) |
| `date` | `2026-11-30` | ISO; **sin fechas futuras** (se descartan) |
| `raw_date` | `30 nov` | texto original de Facebook |
| `text` | `Llegaron las laptops…` | caption, sin botones ni nombre de página |
| `images` | `["https://scontent…"]` | todas las imágenes del post |
| `image_count` | `2` | |
| `scraped_at` | `2026-12-03T10:11:12` | |

## 6. Marketplace (opcional)

Marketplace se scrapea sin sesión y no gasta la cuenta:

```bash
python -m fbscraper marketplace --cities "ciudad-uno,ciudad-dos" --queries "toyota,nissan,moto"

# solo descubrir (rápido) / bajar lo pendiente / refrescar precios
python -m fbscraper marketplace --cities ciudad-uno --queries toyota --discover-only
python -m fbscraper marketplace --fetch-only --limit 200
python -m fbscraper marketplace --fetch-only --refresh --limit 500
```

Salida en `data/marketplace/`: `marketplace.jsonl` (aviso completo),
`marketplace_snapshots.jsonl` (histórico de precio/estado),
`marketplace_candidates.csv` (lo descubierto) y `marketplace.csv` (vista final).

Detalle, cobertura y límites: [`docs/MARKETPLACE.md`](docs/MARKETPLACE.md).

## Comandos

| Comando | Qué hace |
| --- | --- |
| `python -m fbscraper login` | abre el navegador y guarda `cookies.txt` |
| `python -m fbscraper check` | valida sesión y acceso a las páginas |
| `python -m fbscraper scrape` | extrae publicaciones |
| `python -m fbscraper export` | regenera el CSV desde el JSONL (`--since 2026-11-01`) |
| `python -m fbscraper dedup` | quita duplicados del JSONL |
| `python -m fbscraper marketplace` | extrae avisos de Marketplace (grilla + fichas) |

Flags útiles de `scrape`:

```bash
--url https://www.facebook.com/pagina   # sin pages.txt, una o varias veces
--limit 15          # tope de publicaciones por página
--scrolls 5         # cargar más publicaciones (más lento y menos estable)
--workers 1         # una página a la vez (recomendado con una sola cuenta)
--headed            # ver el navegador (depurar)
--proxy http://user:pass@host:port
--photos            # incluir fotos de álbumes (fase best effort)
```

## Configuración

Todo lo de `config.toml` es opcional; ver `config.example.toml` para el detalle
comentado. Lo importante:

| Opción | Default | Para qué |
| --- | --- | --- |
| `workers` | `2` | páginas en paralelo (cada una = 1 Chromium) |
| `headless` | `true` | `false` para ver el navegador |
| `max_posts_per_page` | `40` | tope por página |
| `max_scrolls` | `0` | scrolls extra antes de parsear |
| `delay_between_pages` | `[4.0, 9.0]` | pausa aleatoria entre páginas |
| `min_text_length` | `6` | filtra ruido de la interfaz |
| `download_images` | `false` | bajar imágenes a disco |
| `cookies_file` | `cookies.txt` | jar Netscape |
| `proxy` | — | proxy opcional |

También por entorno: `FB_COOKIES_FILE`, `FB_PROXY`, `FB_HEADLESS`, `FB_WORKERS`.

## Programarlo (cron)

```bash
# todos los días a las 07:00, en el directorio del repo
0 7 * * * cd /ruta/fb-pages-scraper && .venv/bin/python -m fbscraper scrape \
          --pages pages.txt >> data/cron.log 2>&1
```

Dos reglas que evitan disgustos:

1. **Un solo proceso a la vez** (un `pgrep` guard, o `flock`).
2. **Una corrida por día** por cuenta. Más frecuencia = más muros y bloqueos.

## Cómo funciona

1. Abre el muro en modo móvil (`m.facebook.com`) con emulación de iPhone y
   `locale=es-ES` para que las fechas vengan en español.
2. Parsea el HTML **sin navegar post por post**: contenedores
   `div[data-tracking-duration-id]` (fallback `div.bg-s4`), fecha en `span.f5`,
   texto en `div[data-mcomponent="TextArea"]`, imágenes con `scontent`.
3. Por cada publicación busca el **link permanente** con una cascada de 5
   estrategias: `href` en el HTML → click en la fecha → click en el contenedor →
   click en el contenedor `bg-s4` → menú "Copiar enlace".
4. Guarda en JSONL y deduplica por `(página, fecha, texto, primera imagen)`.

Detalle técnico, selectores y decisiones: [`docs/COMO_FUNCIONA.md`](docs/COMO_FUNCIONA.md).
Cookies, caducidad y bloqueos: [`docs/COOKIES.md`](docs/COOKIES.md).
Cuando algo falla: [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md).

## Tests

```bash
pip install pytest
pytest -q
```

La suite no necesita red ni navegador: prueba el parser contra un fixture con la
estructura real de Facebook, la normalización de fechas (es/en, relativas,
futuras) y el almacén JSONL/CSV.

## Estructura

```
fb-pages-scraper/
├── fbscraper/
│   ├── cli.py        # comandos (login, check, scrape, marketplace, export, dedup)
│   ├── posts.py      # parser del muro + link permanente  ← el núcleo de páginas
│   ├── marketplace.py # grilla + ficha pública de Marketplace
│   ├── photos.py     # fotos de álbumes (opcional)
│   ├── dates.py      # fechas de Facebook -> ISO
│   ├── session.py    # cookies Netscape + detección de muros
│   ├── browser.py    # Playwright: contextos, popups, scroll
│   ├── http.py       # GET con curl_cffi (Marketplace sin navegador)
│   ├── storage.py    # JSONL incremental + CSV + dedup (posts y avisos)
│   ├── download.py   # imágenes a disco
│   └── config.py     # config.toml/json + pages.txt
├── tools/            # utilidades sueltas (ver tools/README.md)
├── docs/             # documentación técnica
├── examples/         # pages.example.txt
└── tests/            # suite offline
```

## Limitaciones (leelas antes de confiar en esto)

- **Los selectores cambian.** Facebook rediseña seguido; si un día devuelve 0
  publicaciones, lo primero es mirar el HTML con `--headed` y actualizar
  `posts.py`. El parser está aislado justamente para que sea fácil.
- **La fecha relativa es aproximada** ("hace 2 h" → hoy). La fecha exacta solo
  aparece al abrir el post; el link permanente se resuelve, pero no se navega
  cada publicación para leerla (sería 10× más lento).
- **Páginas privadas / con restricción de edad** requieren sesión válida y aun
  así pueden devolver muro.
- **Fotos de álbumes** (`--photos`) es *best effort*: el layout de álbumes es el
  más frágil de Facebook.
- **No descarga videos** (solo se registra la imagen de portada si aparece).
- **Marketplace es una muestra, no el inventario completo**: cada combinación
  ciudad × búsqueda devuelve ~24 avisos, y una segunda pasada el mismo día
  encuentra más. La ciudad tiene que ser un slug que Facebook resuelva al país
  correcto.
- **Marketplace necesita `curl_cffi`** para funcionar bien: sin esa librería
  Facebook devuelve la grilla vacía o un 403.
- **No interpreta el contenido**: no clasifica, no traduce, no extrae precios.
  Eso va después, con tus propias reglas.
- **Cortes de red**: si Facebook tira el ritmo, bajá `workers`, subí las pausas
  y probá con proxy residencial. No hay reintento automático infinito a
  propósito: es preferible fallar y reintentar mañana que quedar marcado.

## Licencia

MIT — ver [`LICENSE`](LICENSE).
