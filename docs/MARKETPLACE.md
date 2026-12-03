# Facebook Marketplace

Además de los muros de páginas, el scraper puede extraer **avisos de
Marketplace**. Es un camino distinto y bastante más liviano:

```
ciudades × búsquedas ──► /marketplace/{ciudad}/{categoría}?query=…  ──► ids + preview
                                                                  │
                                          /marketplace/item/{id}/ ─┘
                                                    │
                                        JSON embebido: precio, fotos, estado
```

## Lo importante: no hace falta sesión

Medido en producción: **la grilla y la ficha pública responden sin cookies**.
La ficha trae un JSON embebido con precio y moneda, descripción completa,
condición, `creation_time`, ubicación, tipo de vendedor (privado / dealer) y
estado (`is_live`, `is_sold`).

| Paso | Sesión | Ritmo |
| --- | --- | --- |
| descubrimiento (grilla) | no | ~2,7 combinaciones/s |
| ficha | no | ~2,5 avisos/s con 6-8 hilos |

Esto significa que Marketplace **no gasta la cuenta** que usás para los muros.
Para que Facebook no devuelva vacío hace falta `curl_cffi` (imita la huella TLS
de Chrome). Sin esa librería el fallback es `urllib`, que suele recibir una
página vacía o un 403 — el log lo avisa.

## Comandos

```bash
# 1) descubrir + bajar fichas (lo normal)
python -m fbscraper marketplace --cities "ciudad-uno,ciudad-dos" --queries "toyota,nissan,moto"

# 2) solo descubrir (rápido, deja la lista de candidatos)
python -m fbscraper marketplace --cities ciudad-uno --queries toyota --discover-only

# 3) bajar las fichas de lo ya descubierto
python -m fbscraper marketplace --fetch-only --limit 200

# 4) refrescar precio/estado de lo guardado
python -m fbscraper marketplace --fetch-only --refresh --limit 500

# 5) una ficha puntual (debug del parser)
python -m fbscraper marketplace --probe https://www.facebook.com/marketplace/item/123456789/

# 6) ver el HTML crudo de una ficha (cuando cambia el layout)
python -m fbscraper marketplace --probe 123456789 --html-out /tmp/ficha.html
```

Opciones útiles:

| Flag | Para qué |
| --- | --- |
| `--category` | categoría de Marketplace (default `vehicles`; también `propertyrentals`, etc.) |
| `--days 7` | solo avisos publicados en los últimos N días |
| `--limit N` | tope de fichas en esta corrida |
| `--workers N` | hilos (default 6; 8-10 es seguro porque no hay navegador) |
| `--force` | repetir combinaciones ciudad×búsqueda ya hechas |
| `--download-images` | bajar hasta 3 fotos por aviso |
| `--out` | carpeta de salida (default `data/marketplace`) |

## Salida

| Archivo | Contenido |
| --- | --- |
| `marketplace.jsonl` | un registro por aviso (ficha completa) |
| `marketplace_snapshots.jsonl` | una línea por captura de precio/estado (histórico) |
| `marketplace_candidates.jsonl` | lo visto en la grilla que todavía no tiene ficha |
| `marketplace_candidates.csv` | vista plana de los candidatos |
| `marketplace_combos.jsonl` | qué combinación ciudad×búsqueda se corrió y cuándo |
| `marketplace.csv` | **vista final**: un aviso por fila, con el último precio/estado |
| `run.log` | log de la corrida |

Columnas de `marketplace.csv`:

| Columna | Ejemplo |
| --- | --- |
| `id` | `1807230203872727` |
| `title` | `Toyota Hilux 2019 4x4` |
| `price` / `currency` / `price_text` | `12500.0` / `USD` / `US$12,500` |
| `status` | `live` / `sold` / `gone` / `sin_json` |
| `condition` | `Usado - bueno` |
| `description` | texto del aviso |
| `location` | `Ciudad, País` |
| `seller` / `seller_type` / `seller_profile` | `…` / `PRIVATE_SELLER` / `User` |
| `created_at` / `days_listed` / `posted_ago` | `2026-11-30T00:53:20+00:00` / `3.2` / `hace 3 días` |
| `images` / `image_count` | URLs separadas por `;` |
| `search_city` / `search_query` / `category` | cómo se encontró |
| `url` | link permanente |
| `scraped_at` | cuándo se capturó |

## Cómo se cubre el mercado

Una búsqueda sola devuelve ~24 avisos. La cobertura sale de **multiplicar
ciudad × búsqueda**: con 10 ciudades y 60 búsquedas son ~600 combinaciones
(~4-5 minutos) y rondan las 6.000 fichas únicas. Dos reglas:

1. **La grilla es una muestra.** Una segunda pasada el mismo día trae avisos
   nuevos: no esperes ver "todo" en una corrida.
2. **La ciudad tiene que existir como slug de Facebook.** Un slug ambiguo
   puede resolver a una ciudad homónima de otro país y devolver avisos que no
   son del mercado que buscás. Verificá 2-3 fichas de la primera página antes de
   sumar una ciudad nueva.

`marketplace_combos.jsonl` evita repetir combinaciones todos los días: con
`--days N` se saltan las que ya se corrieron en esa ventana.

## Antigüedad y refresco

`creation_time` da la edad exacta del aviso. En la práctica, el mercado activo
es lo publicado en los últimos 14 días; el resto se conserva pero envejece.
Facebook deja de mostrar la fecha relativa a los ~14 días, por eso se usa el
timestamp del JSON y no el texto.

Para mantener precios al día, corré `--fetch-only --refresh`: agrega un snapshot
por aviso (no duplica filas) y el CSV queda con el último valor. El histórico se
puede leer con `ListingStore.price_history(id)`.

## Reglas de uso

- Es **solo lectura**: no contacta vendedores, no guarda avisos, no publica.
- Una corrida por día por defecto. Más frecuencia = más chance de que Facebook
  te devuelva la grilla vacía.
- Las fotos de `scontent` caducan a los pocos días: si las vas a usar,
  `--download-images` en la misma corrida.
- Los datos personales de los vendedores (nombre, perfil) son datos personales:
  si vas a publicar el dataset, agregalo o anonimizalo. `SECURITY.md` aplica.

## Cuando algo falla

| Síntoma | Causa | Arreglo |
| --- | --- | --- |
| 0 avisos en todas las búsquedas | falta `curl_cffi` | `pip install curl_cffi` |
| 0 avisos en una ciudad | slug equivocado / ciudad sin inventario | probar a mano la URL; quitar la ciudad |
| `sin_json` en la ficha | layout nuevo o aviso caído | mirar el HTML con `--html-out` y ajustar `parse_item` |
| precios `1` o `777` | precio de relleno del vendedor | filtrar por banda de precio en tu análisis (no es un bug del scraper) |
| HTTP 429 | demasiadas peticiones | bajar `--workers`, esperar unas horas |
