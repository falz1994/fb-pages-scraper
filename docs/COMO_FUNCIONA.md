# Cómo funciona

Documento técnico: qué hace el scraper, en qué orden, con qué selectores y por
qué está hecho así. Si Facebook cambia el layout, se empieza por acá.

```
                 ┌──────────────────────────────────────────────┐
pages.txt ──────►│ 1. abrir muro (Playwright, móvil, es-ES)      │
                 └───────────────┬──────────────────────────────┘
                                 ▼
                 ┌──────────────────────────────────────────────┐
                 │ 2. parsear HTML (sin navegar post por post)  │
                 │    contenedores → fecha / texto / imágenes   │
                 └───────────────┬──────────────────────────────┘
                                 ▼
                 ┌──────────────────────────────────────────────┐
                 │ 3. link permanente (cascada de 5 estrategias)│
                 └───────────────┬──────────────────────────────┘
                                 ▼
                 ┌──────────────────────────────────────────────┐
                 │ 4. guardar JSONL + dedup + CSV               │
                 └──────────────────────────────────────────────┘
```

---

## 1. Apertura del muro

`fbscraper/browser.py` + `fbscraper/posts.py::open_posts_page`

- Contexto **móvil**: UA de iPhone, viewport 390×844, `is_mobile=True`,
  `device_scale_factor=3`, `locale="es-ES"` y `timezone_id` de la config.
  `m.facebook.com` sirve un HTML mucho más simple que el de escritorio y las
  fechas vienen en español ("24 nov", "hace 3 h").
- `goto(..., wait_until="domcontentloaded")` + 5 s de espera. Facebook hidrata
  el muro después del `DOMContentLoaded`; esos segundos son la diferencia entre
  parsear 10 publicaciones y parsear 0.
- Se cierran popups (`role=dialog` con botón Cerrar/Close) y se libera el scroll.
- Se expanden los textos truncados con `click_see_more` ("Ver más" / "See more")
  y se mueve el foco con flechas (`ArrowUp`) para que el feed termine de
  renderizar.
- Si la pestaña cae en login/checkpoint, se reintenta con `reload(networkidle)`
  (a veces las cookies terminan de aplicarse después del primer `goto`). Tres
  intentos; si sigue el muro, la página se reporta y se sigue con la siguiente.

**Por qué no se navega cada publicación como estrategia principal**: abrir 40
posts son 40 `goto` (~4 s cada uno) = ~3 minutos por página y muchas más chances
de que Facebook corte la sesión. Parsear el muro primero y resolver solo el link
permanente es 10 veces más rápido.

## 2. Parseo del HTML

`fbscraper/posts.py::extract_posts_from_html`

| Qué | Selector |
| --- | --- |
| contenedor del post | `div[data-tracking-duration-id]` con una `img[src*="scontent"]` adentro |
| contenedor alternativo | `div.bg-s4.displayed` (layout viejo), fallback `div.bg-s4[data-action-id]` |
| fecha | `span.f5` dentro del post |
| texto | `div[data-mcomponent="TextArea"][data-type="text"]` (fallback `div.native-text`, `span.f1`) |
| imágenes | `img[src*="scontent"]`, descartando iconos/emojis de la UI |

Reglas del parser:

1. **Se exige imagen y fecha.** Sin fecha no se puede ordenar ni deduplicar; sin
   imagen, la publicación suele ser un estado de texto. Ambas condiciones son
   configurables por código, no por CLI: es el contrato del scraper.
2. **Se descarta el contenedor padre.** Facebook anida
   `data-tracking-duration-id`: el externo abarca el post completo y el interno
   el cuerpo. Heurística: si un contenedor tiene **más de una fecha distinta**,
   es un envoltorio y se ignora; si dos contenedores comparten la primera imagen
   y uno contiene al otro, se conserva el del **texto más corto**.
3. **Se filtra la interfaz**: contadores ("12 comentarios"), botones ("Me gusta",
   "Compartir"), fechas sueltas, teléfonos y textos de menos de
   `min_text_length` caracteres. El nombre de la página viene en un bloque
   `bg-s8`/`bg-s10` que se excluye del caption.
4. **Se juntan todas las imágenes** del post (la original solo guardaba una, y
   solo si el caption era corto). El tope son 25 por publicación.
5. El texto se normaliza con `NFC`, se colapsan espacios y se cortan los
   marcadores "... Ver más" / "… See more".

### Fechas

`fbscraper/dates.py` traduce a ISO:

| Facebook | ISO |
| --- | --- |
| `hace 3 horas`, `5 d`, `2 sem`, `hace 6 dias` | hoy / hoy−5d / hoy−14d / hoy−6d |
| `24 nov`, `Nov 24` | año en curso |
| `24 nov 2025`, `24 de noviembre de 2025`, `Nov 24 2025` | año indicado |
| `24/11/2025` (dd/mm) y `11/24/2025` (mm/dd) | año indicado |

**Guarda de plausibilidad**: una fecha futura se descarta y el post no se
guarda. Facebook mete fechas futuras cuando el caption anuncia una promo ("este
viernes 13 de diciembre") y el parser podría confundirla con la fecha del post.

Cuando hace falta la fecha exacta de una foto o un post viejo, existe
`plausible_date_from_body()`: prefiere la línea que empieza con el día de la
semana ("jueves, 12 de noviembre de 2025 a las 11:21 am") y descarta futuras.

## 3. Link permanente

`fbscraper/posts.py::find_post_url`

Cascada, de la más barata a la más cara:

1. **`href` en el HTML** — se busca el `<a>` cuyo texto/aria-label coincide con
   la fecha y se devuelve limpio (sin `__tn__`, `__cft__`, etc.).
2. **Click en la fecha** — `span.f5` → ancestro con `tabindex="0"` y
   `aria-label` → click → leer `page.url`. Es la estrategia que más funciona en
   el layout móvil actual.
3. **Click en el contenedor** (`data-action-id`).
4. **Click en el contenedor `bg-s4`** que contiene la fecha.
5. **"Más opciones" → "Copiar enlace"** — se intercepta `navigator.clipboard`
   para leer el link aunque el navegador no permita leer el portapapeles real.

Después de cada click se **vuelve al muro** (`go_back` o `goto`) para no perder
el contexto del siguiente post. Si al abrir la publicación aparece el login wall,
se devuelve `LOGIN_WALL` y la página se corta: seguir con el resto solo gasta
sesión.

Si ninguna estrategia funciona, **la publicación se guarda igual** (`url` vacío).
Es preferible un registro sin link que perder el texto y las imágenes.

## 4. Guardado, dedup y reanudación

`fbscraper/storage.py`

- Se escribe **una línea JSON por publicación** en `posts.jsonl` en el momento en
  que se extrae (`fsync` implícito del `with open`). Si el proceso muere, no se
  pierde nada de lo anterior.
- Clave de dedup de un post:
  `(página, fecha, texto_normalizado[:80], ruta_de_la_1ª_imagen)`.
  La imagen **sin query string** porque Facebook cambia `oe=`/`stp` entre cargas
  pero la foto es la misma. La fecha en la clave evita que dos flyers con el
  mismo caption de días distintos colapsen en uno.
- Clave de una foto: `(página, url, ruta_de_la_imagen)`.
- Al arrancar se indexa el JSONL existente: la corrida siguiente salta lo ya
  guardado. Si una página devuelve **3 publicaciones ya guardadas seguidas**, se
  corta esa página (early-exit): es señal de que no hay nada nuevo.
- `export` regenera el CSV completo desde el JSONL; `dedup` limpia el JSONL.

## 5. Concurrencia

Cada *worker* abre **su propio Chromium** y procesa un subconjunto de páginas
(`pages[i::workers]`). El `PostStore` está protegido con un lock, así que las
escrituras no se pisan.

Con una sola cuenta de Facebook, `workers = 1` es lo sensato: el paralelismo
aumenta mucho el riesgo de checkpoint. Con 2-3 cuentas o proxies distintos,
2-3 workers.

## 6. Muros: los tres escenarios

| Señal | Significa | Qué hacer |
| --- | --- | --- |
| `/login` en la URL o `m_login_email`/`m_login_password` en el HTML | no hay sesión | `python -m fbscraper login` |
| `/checkpoint/` o "confirm you're human" | verificación anti-bot | resolver la verificación en un navegador normal con esa cuenta y volver a exportar cookies |
| La página carga pero **0 publicaciones** | versión degradada por ritmo/rate limit | bajar `workers`, subir las pausas, esperar unas horas, usar proxy |

El scraper **no** intenta resolver captchas ni evadir bloqueos a la fuerza: si te
marcan, reintentar empeora el bloqueo.

## 7. Cuando Facebook cambia el layout

Síntoma: `0 publicación(es)` en todas las páginas con sesión válida.

1. Guardá el HTML real:

   ```bash
   python tools/volcar_html.py https://www.facebook.com/tu-pagina --headed
   # deja data/debug/tu-pagina.html
   ```

2. Buscá en ese HTML las publicaciones y anotá los atributos que las envuelven:

   ```bash
   grep -o 'data-tracking-duration-id' pagina.html | wc -l
   grep -o 'class="[^"]*bg-s[0-9]*[^"]*"' pagina.html | sort | uniq -c | sort -rn | head
   ```

3. Ajustá `find_post_containers()` y/o las listas de selectores en `posts.py`.
   El resto del flujo (fechas, descripción, imágenes, guardado) no cambia.
4. Agregá un caso al fixture (`tests/fixtures/`) y un test: así la próxima
   rotura se detecta sin salir a la red.

## 8. Decisiones que parecen raras y no lo son

- **No se usa la API de Facebook**: la Graph API para páginas requiere permisos y
  token de la página; no sirve para recolectar publicaciones de terceros.
- **No se usa `requests` + parsing del HTML crudo**: Facebook sirve el muro
  vacío sin JavaScript. Hace falta un navegador.
- **La sesión va en `cookies.txt` (Netscape)** y no en un perfil de Chromium
  persistente: es portable, se puede auditar, rota fácil y no arrastra estado
  raro entre corridas.
- **El CSV no es la fuente de verdad**: el JSONL se agrega por línea (seguro ante
  cortes) y el CSV se regenera. Así no se corrompe el archivo grande.
- **Salida en CSV con `utf-8-sig`**: Excel en Windows abre los acentos bien.
