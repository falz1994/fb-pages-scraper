# Cookies y sesión

## Por qué hacen falta

Sin sesión, Facebook sirve a `m.facebook.com` una versión recortada: menos
publicaciones y, en muchas páginas, un muro de login. Con cookies de una cuenta
logueada el muro se ve completo. También reduce los falsos "0 publicaciones".

Las cookies que importan son las de `facebook.com`:

| Cookie | Para qué |
| --- | --- |
| `c_user` | id de la cuenta logueada (la que manda) |
| `xs` | token de sesión |
| `datr`, `sb` | identificadores del navegador/dispositivo |
| `fr`, `presence` | actividad; no son imprescindibles |

`c_user` + `xs` alcanzan para navegar. Si falta `c_user`, no hay sesión.

## Formato

`cookies.txt` en formato **Netscape** (el de `curl`/`wget`), una cookie por
línea, siete campos separados por TAB:

```
.facebook.com	TRUE	/	TRUE	1900000000	c_user	100012345678901
```

`dominio · flag · path · secure · expiración (epoch) · nombre · valor`

Ventajas de este formato: es texto plano auditable, portable entre máquinas y
fácil de rotar. El scraper lo carga con `context.add_cookies()` de Playwright.

## Generarlas

```bash
python -m fbscraper login
```

- Abre un Chromium **visible** en `facebook.com/login`.
- Logeate a mano (usuario, contraseña, 2FA, captcha si aparece).
- El comando detecta la sesión y escribe `cookies.txt` con permisos `600`.

No hay login automático con usuario/contraseña **a propósito**: automatizar el
login dispara verificaciones, y guardar la contraseña en un archivo es peor que
guardar la cookie.

### Alternativa: importar cookies de tu navegador

Si ya tenés la sesión en Chrome/Firefox, exportá las cookies de `facebook.com`
con una extensión (por ejemplo *Get cookies.txt LOCALLY* o *Cookie-Editor*,
formato Netscape) y guardalas como `cookies.txt`. Si la extensión exporta JSON:

```bash
python tools/cookies_json_a_netscape.py cookies.json cookies.txt
```

## Cuándo caducan

Facebook no da un vencimiento fijo. La sesión se invalida cuando:

- pasan semanas sin actividad,
- entrás desde otra IP o país (por ejemplo, del servidor y de tu casa),
- usás la misma cuenta en otro navegador y "cerrás sesión en todos los
  dispositivos",
- Facebook detecta ritmo de bot (muchas páginas seguidas, muchas horas),
- resolviste un checkpoint o cambio de contraseña.

Síntomas: `check` dice `MURO` o `SIN sesión`; el scrape devuelve 0
publicaciones; aparece "confirm you're human".

**Arreglo**: volver a correr `login`. Si el checkpoint persiste, resolvelo en un
navegador normal (no headless) con esa misma cuenta y volvé a exportar.

## Buenas prácticas

1. **Cuenta dedicada.** No uses tu cuenta personal: scraper = cuenta aparte, sin
   amigos, sin datos sensibles.
2. **Una corrida por día.** Cada página extra son ~1 minuto de navegación real.
3. **Ritmo humano**: `workers = 1` y `delay_between_pages = [6, 15]` es más
   lento pero muchísimo más estable que 4 workers en paralelo.
4. **Misma IP**: si el servidor sale por un proxy, que sea siempre el mismo
   (`proxy` en la config); el cambio de IP es la causa nº 1 de "sesión muerta".
5. **Un archivo por cuenta**: `cookies_a.txt`, `cookies_b.txt` + `--cookies`.

## Seguridad

`cookies.txt` **es equivalente a la contraseña**: quien lo tiene puede usar la
cuenta hasta que caduque.

- Ya está en `.gitignore`; verificá `git status` antes de cada push.
- No lo mandes por chat, mail ni lo subas a ningún lado.
- En el servidor: `chmod 600 cookies.txt` (el comando `login` ya lo hace).
- Si se filtró: cambiá la contraseña de esa cuenta y "cerrar sesión en todos los
  dispositivos". Las cookies viejas mueren solas.

## Verificar rápido

```bash
python -m fbscraper check --pages pages.txt
```

```
  cookies.txt : cookies.txt (existe, 8 cookies)
  tiene c_user: sí
  facebook.com : sesión activa
  mi-pagina    : 12 publicación(es)
```

Si `tiene c_user` es `NO`, el archivo está incompleto: volvé a exportarlo.
