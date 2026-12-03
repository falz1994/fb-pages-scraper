# Seguridad

## Lo que este repo **no** contiene

- ni `.env` ni credenciales,
- ni `cookies.txt`,
- ni API keys, tokens ni contraseñas,
- ni la lista real de páginas ni nombres de clientes.

`.gitignore` bloquea `cookies.txt`, `config.toml`, `config.json` y `pages.txt`
para que un `git add -A` accidental no suba datos propios.

**Antes de cada push**:

```bash
git status --short
git ls-files | grep -Ei 'cookie|\.env|pages|config\.(toml|json)$'   # no debe devolver nada
```

## Manejo de cookies

`cookies.txt` es equivalente a la contraseña de la cuenta:

- permisos `600` (el comando `login` los aplica),
- no se comparte por chat/mail,
- no se sube a ningún repositorio ni a un bucket público,
- si se filtró: cambiá la contraseña y cerrá sesión en todos los dispositivos.

## Datos de Marketplace

Los avisos de Marketplace incluyen **datos de personas** (nombre del vendedor,
perfil, ubicación). Si vas a publicar o compartir el dataset:

- no publiques `seller` / `seller_profile` sin anonimizar,
- no cruces avisos con datos de contacto,
- aplicá la ley de protección de datos de tu país.

El scraper guarda lo que Facebook muestra públicamente; el uso posterior es tu
responsabilidad.

## Reportar un problema

Si encontrás una credencial o un dato personal en este repositorio, abrí un issue
(o contactá al mantenedor) **sin pegar el dato**: indicá el archivo y la línea.
