# API Reference — SquidManager

La API tiene 27 routers y 144 endpoints.

## Idioma de las respuestas

Los mensajes de error se devuelven en **español, inglés o portugués** según la
cabecera `Accept-Language` de la petición. Sin cabecera, o con un idioma que no
se soporte, responde en español.

```bash
curl -H "Accept-Language: en" ...   # {"detail":"Rule not found"}
curl -H "Accept-Language: pt" ...   # {"detail":"Regra não encontrada"}
```

Se admite la lista completa que manda un navegador
(`en-US,en;q=0.9,es;q=0.8`): se usa la primera coincidencia. Detalles en
[idiomas.md](idiomas.md).

## Las métricas se sirven en dos rutas

`/api/metrics/*` y `/api/panel/*` son **el mismo conjunto de endpoints**. El
panel web usa `/api/panel`, y no es un capricho: los bloqueadores de anuncios y
los filtros de privacidad (uBlock, AdGuard, los escudos de Brave) cortan por
defecto cualquier URL que contenga «metrics» porque la asocian a telemetría. La
petición no llega a salir del navegador, así que en el servidor no queda ni
rastro y el dashboard se queda cargando para siempre sin nada que lo explique.

Si consumes la API desde un script o desde otro sistema, `/api/metrics` te sirve
igual: ahí no hay extensiones de navegador de por medio. Si la consumes **desde
un navegador**, usa `/api/panel`.

**La documentación interactiva (Swagger/OpenAPI) no se alcanza desde fuera del
servidor.** El puerto 8000 no se publica al host, así que
`http://TU_SERVIDOR:8000/docs` no responde; en una máquina con otros servicios
esa dirección puede llevarte incluso a la API de otro contenedor. Y solo se
registra con `DEBUG=true`: con el valor por defecto devuelve 404.

Para consultarla, con `DEBUG=true` y desde el propio servidor, hay que ir a la
IP del contenedor del backend:

```bash
curl http://$(docker inspect squidmgr-backend --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}'):8000/openapi.json
```

Ver la interfaz de Swagger en el navegador requiere un túnel SSH hasta esa IP,
que el servidor alcanza pero tu equipo no. Deja `DEBUG=false` al terminar: la
ruta se sirve sin autenticación.

El panel consume la API por `/api/` a través de nginx, y ese camino sí está
publicado en el puerto del panel.

---

## Autenticación

Todas las rutas (excepto `/api/auth/login`) requieren un token JWT en el header:

```
Authorization: Bearer <token>
```

### Login

```http
POST /api/auth/login
Content-Type: application/x-www-form-urlencoded

username=admin&password=tu_contraseña
```

**Respuesta:**
```json
{
  "access_token": "eyJhbG...",
  "token_type": "bearer",
  "must_change_password": false,
  "role": "superadmin"
}
```

`must_change_password` en `true` indica que el panel debe forzar el cambio de contraseña antes de dejar continuar (ocurre en el primer acceso de cualquier cuenta nueva). El login está limitado a 10 intentos por minuto por IP y 5 por minuto por cuenta; al superarlo responde `429`.

### Info del admin actual

```http
GET /api/auth/me
Authorization: Bearer <token>
```

---

## Usuarios del Proxy

### Listar usuarios
```http
GET /api/proxy-users/?limit=1000&offset=0
Authorization: Bearer <token>
```

`limit` (1-5000, por defecto 1000) y `offset` (por defecto 0) son opcionales.

**Respuesta:**
```json
[
  {
    "id": 1,
    "username": "jperez",
    "enabled": true,
    "active": true,
    "expires_at": null,
    "created_at": "2026-08-22T00:08:02",
    "updated_at": "2026-08-22T00:08:02"
  }
]
```

`active` distingue "habilitado" de "puede navegar ahora mismo": un usuario habilitado pero con `expires_at` en el pasado tiene `enabled: true` y `active: false`.

### Crear usuario
```http
POST /api/proxy-users/
Authorization: Bearer <token>
Content-Type: application/json

{
  "username": "nuevo_usuario",
  "password": "contraseña_de_8_caracteres_o_mas",
  "enabled": true,
  "expires_at": null
}
```

### Actualizar usuario
```http
PUT /api/proxy-users/{id}
Authorization: Bearer <token>
Content-Type: application/json

{
  "password": "nueva_contraseña",
  "enabled": false
}
```

Deshabilitar un usuario, cambiarle la contraseña, o hacer que su `expires_at` quede en el pasado, purga automáticamente la caché de credenciales de Squid (afecta a todos los usuarios: es una limitación de Squid, no de la API).

### Eliminar usuario
```http
DELETE /api/proxy-users/{id}
Authorization: Bearer <token>
```

### Activar/Desactivar usuario
```http
PATCH /api/proxy-users/{id}/toggle
Authorization: Bearer <token>
```

### Resetear contraseña
```http
POST /api/proxy-users/{id}/reset-password
Authorization: Bearer <token>
```

Genera una contraseña aleatoria de 16 caracteres, la aplica y purga la caché de credenciales. La respuesta incluye la nueva contraseña en claro — es la única vez que se muestra.

```json
{
  "status": "ok",
  "message": "Contraseña de 'jperez' reseteada. El usuario deberá re-autenticarse.",
  "new_password": "aB3kL9mP2xQ7rT4v"
}
```

### Importar usuarios desde un archivo
```http
POST /api/proxy-users/import
Authorization: Bearer <token>
Content-Type: multipart/form-data

file=@usuarios.csv  modo=crear|crear_o_actualizar  simular=true|false  segundo_plano=true|false
```

Columnas reconocidas (CSV, Excel o texto): usuario, contraseña, nombre, email, habilitado y caduca. `simular=true` (por defecto) solo valida y
devuelve el informe: `a_crear`, `a_actualizar`, `omitidos`, `errores` por fila y `segundos_estimados`. Si el usuario no trae contraseña se
genera una; la contraseña no puede pasar de 72 bytes.

**Segundo plano.** Con `segundo_plano=true` (lo que usa el panel) el máximo es de 20 000 filas y, con `simular=false`, la respuesta llega enseguida
con `"tarea": "<id>"`. El progreso se consulta con:

```http
GET /api/proxy-users/import/estado/<id>
→ {"estado": "en_curso|terminada|error", "fase": "calculando|guardando", "hechos": 120, "total": 400, "segundos": 12}
```

Al terminar incluye `informe` con `creados`, `actualizados` y las `credenciales` generadas, que se entregan **una sola vez**. Solo puede haber una
importación a la vez (`409` si hay otra en curso). Sin `segundo_plano` el máximo son 5000 filas y la respuesta llega cuando todo terminó.

### Regenerar el fichero de contraseñas
```http
POST /api/proxy-users/sync
Authorization: Bearer <token>
```

Vuelve a escribir `squid_passwd` aplicando las caducidades vencidas desde la última escritura, sin esperar a que otro cambio lo dispare.

## Cuotas de navegación

Límite de datos **por nombre de usuario** — local o importado de LDAP, da igual, viven en su propia tabla (`navigation_quotas`) en vez de ser columnas de `proxy_users`, justo para no dejar afuera a los usuarios LDAP. Periodo `daily`, `weekly` o `monthly`, con reinicio automático al empezar el siguiente.

### Listar todas las cuotas
```http
GET /api/quotas/
Authorization: Bearer <token>
```

**Respuesta:**
```json
[
  {
    "id": 3,
    "username": "jperez",
    "quota_bytes": 5368709120,
    "quota_period": "monthly",
    "quota_action": "cut",
    "quota_throttle_bytes_per_sec": null,
    "quota_bytes_used": 1204582,
    "quota_period_started_at": "2026-09-01T00:00:00"
  }
]
```

`quota_bytes_used` y `quota_period_started_at` son estado en vivo, actualizado por un hilo de fondo — no algo que se edite a mano.

### Crear o reemplazar la cuota de un usuario
```http
PUT /api/quotas/{username}
Authorization: Bearer <token>
Content-Type: application/json

{
  "quota_bytes": 5368709120,
  "quota_period": "monthly",
  "quota_action": "cut",
  "quota_throttle_bytes_per_sec": null
}
```

`{username}` tiene que ser un usuario local (`proxy_users`) o LDAP (`ldap_users`) que ya exista — si no, 404. Si el usuario ya tenía una cuota **aplicada** (cortado o limitado), guardar una nueva la revierte primero y deja que el hilo de fondo la vuelva a evaluar desde cero en su próxima vuelta.

### Aplicar la misma cuota a varios usuarios de una vez
```http
POST /api/quotas/bulk
Authorization: Bearer <token>
Content-Type: application/json

{
  "usernames": ["jperez", "mgomez", "ana.lopez"],
  "quota_bytes": 5368709120,
  "quota_period": "monthly",
  "quota_action": "cut"
}
```

Pensado para no repetir el mismo formulario uno por uno cuando hay que ponérsela, por ejemplo, a 50 usuarios importados de Active Directory. Es "mejor esfuerzo": un nombre inválido no aborta a los demás.

**Respuesta:**
```json
{
  "aplicadas": [ /* mismo formato que el PUT individual, una por usuario */ ],
  "errores": ["typo_de_usuario: 'typo_de_usuario' no es un usuario local ni LDAP conocido."]
}
```

### Quitar la cuota de un usuario
```http
DELETE /api/quotas/{username}
Authorization: Bearer <token>
```

Si estaba aplicada (cortado o limitado), lo revierte en el acto.

### Cómo se aplica

- **`quota_action: "cut"`** (por defecto) — al agotarse, deshabilita al usuario: exactamente como `PATCH /api/proxy-users/{id}/toggle` si es local, o como `PATCH /api/ldap/users/{id}/toggle` si es LDAP (purga de credenciales incluida en los dos casos). Se reactiva solo al empezar el periodo siguiente.
- **`quota_action: "throttle"`** — en vez de cortar, crea automáticamente una regla de [Delay Pools](#delay-pools) (la página "Ancho de banda" del panel) con el límite de `quota_throttle_bytes_per_sec`, y la borra sola al empezar el periodo siguiente.

Un hilo de fondo (`quota_service.py`) sigue el `access.log` como `tail -f` para sumar bytes por usuario, revisa cada ~15s si alguna cuota se agotó o si le tocó reiniciar el periodo, y aplica el cambio de inmediato (no espera a "Aplicar cambios" del panel: es cumplimiento automático, no una edición a revisar).

**Nota de rendimiento:** cortar a un usuario reinicia Squid por completo para purgar credenciales (`systemctl restart squid`), no un `-k reconfigure` liviano — medido en vivo, puede tardar **~45 segundos**. Si varias cuotas se agotan en la misma vuelta del hilo, se procesan una por una: con muchos usuarios cortándose a la vez, esa vuelta puede tardar varios minutos antes de que el hilo quede libre para la siguiente. No afecta a Squid mientras tanto (sigue sirviendo tráfico normalmente durante su propio reinicio, salvo el pequeño corte inherente a reiniciar), pero si esto llega a ser un cuello de botella real con muchos usuarios, es candidato a revisar más adelante.

## Cuotas por grupo

Mismo mecanismo que las cuotas de usuario, pero el límite es un **pool compartido** entre todos los integrantes de un grupo (`group_quotas`), en vez de un límite individual. Solo admite grupos **locales**: un grupo LDAP resuelve su membresía en vivo contra el directorio, así que no hay de dónde sumar el consumo de cada integrante.

### Listar todas las cuotas de grupo
```http
GET /api/group-quotas/
Authorization: Bearer <token>
```

**Respuesta:** mismo formato que `GET /api/quotas/`, con `group_name` en vez de `username`.

### Crear o reemplazar el pool compartido de un grupo
```http
PUT /api/group-quotas/{group_name}
Authorization: Bearer <token>
Content-Type: application/json

{
  "quota_bytes": 53687091200,
  "quota_period": "monthly",
  "quota_action": "cut",
  "quota_throttle_bytes_per_sec": null
}
```

`{group_name}` tiene que ser un grupo local existente — 404 si no existe, 400 si es un grupo LDAP. Igual que con la cuota de usuario, si ya estaba aplicada (cortado o limitado), guardarla de nuevo la revierte primero.

### Quitar el pool compartido de un grupo
```http
DELETE /api/group-quotas/{group_name}
Authorization: Bearer <token>
```

Si estaba aplicada, revierte a **todos** los integrantes del grupo en el acto.

### Cómo se aplica

- **`quota_action: "cut"`** — al agotarse el pool, deshabilita a **todos** los integrantes actuales del grupo (no solo a quien hizo consumir el último byte).
- **`quota_action: "throttle"`** — crea un Delay pool con una ACL de tipo `tag` que cubre al grupo entero.

Para dar a cada integrante su **propia** cuota individual en vez de un pool compartido, se usa `POST /api/quotas/bulk` con la lista de miembros del grupo — es lo que hace el botón "Por miembro…" del panel, no un endpoint aparte.

---

## Grupos de usuarios

Dos orígenes (`source`):
- **`local`** (por defecto): mapea a una ACL `proxy_auth` con una lista de miembros propia (locales o LDAP, pero elegidos uno por uno a mano).
- **`ldap`**: la pertenencia se consulta **en vivo contra el directorio** en cada request, sin sincronizar nada — vía una ACL externa (`external_acl_type`, helper `squid/ldap_group_helper.py`). No usa `members`; en su lugar usa `ldap_group_name` (el `cn`/`sAMAccountName` exacto del grupo en el directorio) y `ldap_group_nested` (si además de miembros directos hay que contar grupos anidados — solo Active Directory, vía su regla de coincidencia recursiva `1.2.840.113556.1.4.1941`).

Requiere LDAP activado y configurado ([LDAP / Active Directory](#ldap--active-directory)) para crear un grupo `ldap`. La excepción de SSL Bump por grupo (`no_bump`) todavía no está disponible para este origen.

### Listar grupos
```http
GET /api/groups/
Authorization: Bearer <token>
```

**Respuesta:**
```json
[
  {"id": 1, "name": "Comerciales", "description": "Equipo comercial", "no_bump": false,
   "source": "local", "ldap_group_name": null, "ldap_group_nested": false,
   "members": ["jperez", "mgarcia"]},
  {"id": 2, "name": "ad_domainadmins", "description": "Administradores del dominio", "no_bump": false,
   "source": "ldap", "ldap_group_name": "Domain Admins", "ldap_group_nested": true,
   "members": []}
]
```

### Crear grupo local
```http
POST /api/groups/
Authorization: Bearer <token>
Content-Type: application/json

{"name": "Comerciales", "description": "Equipo comercial"}
```

### Crear grupo de LDAP/Active Directory
```http
POST /api/groups/
Authorization: Bearer <token>
Content-Type: application/json

{
  "name": "ad_domainadmins",
  "source": "ldap",
  "ldap_group_name": "Domain Admins",
  "ldap_group_nested": true
}
```

`ldap_group_nested: false` (por defecto) solo cuenta membresía directa — funciona contra cualquier directorio LDAPv3. `true` además cuenta grupos anidados, pero es específico de Active Directory.

### Actualizar grupo
```http
PUT /api/groups/{id}
Authorization: Bearer <token>
Content-Type: application/json

{"name": "Comerciales-2027"}
```

Se rechaza con `409` si el nombre actual está referenciado por alguna regla de acceso o delay pool — el mensaje indica cuál.

### Eliminar grupo
```http
DELETE /api/groups/{id}
Authorization: Bearer <token>
```

Mismo bloqueo que renombrar: `409` si sigue en uso.

### Añadir miembro
```http
POST /api/groups/{id}/members
Authorization: Bearer <token>
Content-Type: application/json

{"username": "jperez"}
```

Aplica la configuración a Squid de inmediato (equivalente a pulsar "Aplicar cambios", pero solo con `reconfigure`, sin cortar conexiones).

### Quitar miembro
```http
DELETE /api/groups/{id}/members/{username}
Authorization: Bearer <token>
```

Aplica la configuración y purga la caché de credenciales, ya que quitar a alguien de un grupo puede revocarle acceso que ya tenía autenticado.

---

## ACLs

### Listar ACLs
```http
GET /api/acls/?limit=1000&offset=0
Authorization: Bearer <token>
```

`limit` (1-5000, por defecto 1000) y `offset` (por defecto 0) son opcionales. `is_category` (`true`/`false`, opcional) filtra por categorías de dominio o por ACLs técnicas — sin el parámetro, devuelve todas. Ver [Categorías de dominios](#categorías-de-dominios) más abajo.

### ACLs sin usar
```http
GET /api/acls/unused
Authorization: Bearer <token>
```

Devuelve los nombres de las ACLs que no están referenciadas por ninguna regla ni delay pool — existen pero no bloquean ni permiten nada por sí solas.

### Crear ACL
```http
POST /api/acls/
Authorization: Bearer <token>
Content-Type: application/json

{
  "name": "redes_sociales",
  "type": "dstdomain",
  "value": ".facebook.com .twitter.com",
  "description": "Bloquear redes sociales",
  "enabled": true
}
```

**Tipos soportados (29):** `src`, `dst`, `srcdomain`, `dstdomain`, `srcdom_regex`, `dstdom_regex`, `url_regex`, `urlpath_regex`, `port`, `myport`, `localport`, `proto`, `method`, `browser`, `referer_regex`, `time`, `proxy_auth`, `proxy_auth_regex`, `maxconn`, `max_user_ip`, `ident`, `arp`, `req_mime_type`, `rep_mime_type`, `http_status`, `snmp_community`, `ssl::server_name`, `ssl::server_name_regex`, `at_step`. Ver [docs/configuration.md](configuration.md) para la lista completa con ejemplos.

El nombre debe empezar por una letra, usar solo letras/números/guion/guion bajo, y no coincidir con los nombres que usa internamente la plantilla (`all`, `localnet`, `authenticated`, etc.). El valor no puede contener saltos de línea.

### Actualizar ACL
```http
PUT /api/acls/{id}
Authorization: Bearer <token>
Content-Type: application/json

{
  "value": ".facebook.com .twitter.com .instagram.com",
  "enabled": true
}
```

Renombrar se rechaza con `409` si alguna regla usa el nombre actual.

### Eliminar ACL
```http
DELETE /api/acls/{id}
Authorization: Bearer <token>
```

Se rechaza con `409` si alguna regla de acceso la está usando, indicando cuál.


### Acción en bloque sobre ACLs
```http
POST /api/acls/bulk
Authorization: Bearer <token>
Content-Type: application/json

{"ids": [3, 4, 7], "accion": "delete"}
```

`accion` es `delete`, `enable` o `disable` (hasta 1000 ids). Responde `{"hechas": ["nombre", ...], "omitidas": [{"id": 4, "name": "x", "motivo": "En uso: ..."}]}`.
Eliminar no borra una ACL que use alguna regla de acceso o de ancho de banda: queda en `omitidas` con el motivo.

### Carga masiva de ACLs desde archivo
```http
POST /api/acls/bulk-domains
Authorization: Bearer <token>
Content-Type: multipart/form-data

file: dominios.txt
acl_name: blocklist_grande
modo: reemplazar
acl_type: dstdomain
description: (opcional)
```

Para listas grandes, una entrada por línea (líneas vacías o que empiezan con `#` se ignoran, los duplicados se quitan). `acl_type` admite `dstdomain`, `dstdom_regex`, `src`, `dst`, `url_regex`, `urlpath_regex` y `port`; cualquier otro da 400. Cada línea se valida según el tipo y las inválidas se devuelven en `rechazados` (las 20 primeras) y `total_rechazados`:

| Tipo | Línea válida |
|---|---|
| `dstdomain`, `dstdom_regex` | dominio |
| `src`, `dst` | IP, red CIDR o con máscara, o rango `a-b` (IPv4 o IPv6) |
| `url_regex`, `urlpath_regex` | expresión regular sin espacios que compile |
| `port` | puerto 0-65535 o rango `a-b` |

Por encima de 200 entradas la ACL pasa a ser de archivo (Squid lo lee directo). El campo de la respuesta se sigue llamando `dominios_importados` por compatibilidad, aunque cuente entradas de cualquier tipo.

`is_category` (`true`/`false`, opcional, default `false`): marca la ACL resultante como una categoría de dominio — la muestra en la pantalla **Categorías de dominios** del panel en vez de (o además de) la lista general de ACLs. No cambia en nada cómo Squid la usa: para Squid, una categoría es una ACL de dominios como cualquier otra.

### Categorías de dominios

Una categoría (ej. "Redes sociales") **es una ACL con `is_category=true` y tipo `dstdomain`/`dstdom_regex`** — no hay endpoints nuevos: se crean y se cargan con los mismos `POST /api/acls/` y `POST /api/acls/bulk-domains` de arriba, pasando `is_category: true`. `GET /api/acls/?is_category=true` lista solo las categorías; se pueden referenciar por nombre en reglas de acceso y delay pools exactamente igual que cualquier otra ACL, sin ningún paso extra. El backup/restore de la plataforma (ver [backup-restore.md](backup-restore.md)) las incluye e identifica como tales.

`display_name` (opcional, en `AclCreate`/`AclUpdate`/`AclResponse`): nombre amigable para mostrar en el panel (ej. "Redes sociales"), separado de `name` — que sigue siendo el identificador técnico real de la ACL en `squid.conf` (ej. `hagezi_social`) y el que hay que usar para referenciarla desde una regla o un delay pool. `NULL`/cadena vacía = el panel muestra `name`. Pensado sobre todo para las categorías predefinidas de HaGeZi, cuyo nombre técnico lleva el prefijo `hagezi_` a propósito (para que se note de dónde vienen) pero no es lo más legible para mostrar tal cual.

Una categoría con `source=file` (por encima del umbral, ver más abajo) **sí se puede editar** vía `PUT /api/acls/{id}` — `display_name`, `description`, `enabled` y `sync_url` (para desconectar la sincronización automática, mandando `""`) se aceptan igual que en cualquier ACL. Lo único que se rechaza con 400 es mandar `value`: la lista de dominios de una ACL de archivo se cambia con `POST /api/acls/bulk-domains` (mismo nombre, modo `agregar` o `reemplazar`) o, si está sincronizada, con `POST /api/acls/{id}/sync-now`.

Por debajo del umbral configurado (200 dominios) la ACL queda **inline**, igual que una creada a mano; por encima pasa a **file**: un archivo aparte que Squid lee directo, no una línea de `squid.conf` con miles de entradas. El umbral se reevalúa en cada carga — una lista que creció puede pasar de inline a file, y una que se redujo puede volver.

`modo`:
- `reemplazar` (default): el archivo define la lista completa, pisa lo que hubiera.
- `agregar`: se suma a lo que ya había en la ACL, sin duplicar.

**Respuesta:**
```json
{
  "acl": { "id": 12, "name": "blocklist_grande", "type": "dstdomain", "source": "file", "...": "..." },
  "dominios_importados": 4500,
  "dominios_nuevos": 4500,
  "rechazados": ["linea-invalida-1", "linea-invalida-2"],
  "total_rechazados": 2
}
```

`rechazados` trae como mucho las primeras 20 líneas rechazadas (`total_rechazados` da el conteo real). Límite de la lista combinada: 10.000.000 de dominios (`MAX_DOMINIOS_POR_CARGA`) — pensado como cortafuegos ante un archivo descomunal por error, no como techo real de uso.

### Sincronizar una categoría desde una fuente externa (HaGeZi)

```http
POST /api/acls/hagezi-preset
Authorization: Bearer <token>
```

Crea (o reconecta) 9 categorías predefinidas a partir de listas públicas de [HaGeZi dns-blocklists](https://github.com/hagezi/dns-blocklists) (GPL-3.0): apuestas, contenido adulto, piratería, redes sociales, sitios falsos, evasión del proxy (DNS cifrado/VPN/Tor), pop-ups, amenazas de seguridad y acortadores de URL. Cada una queda con `sync_url` cargado y se sincroniza **ahora mismo** (no hace falta esperar al refresco diario). Nombres con prefijo `hagezi_` para distinguirlas de las propias.

```http
POST /api/acls/{acl_id}/sync-now
Authorization: Bearer <token>
```

Dispara una sincronización inmediata de una categoría que ya tiene `sync_url` configurado (400 si no lo tiene). Devuelve la ACL actualizada, con `last_synced_at` y `last_sync_status`.

**Cómo funciona la sincronización automática:** un hilo de fondo del backend (mismo patrón que el chequeo de actualizaciones, no depende de `systemd` ni de `cron` — funciona igual en Docker y en nativo) refresca **una vez al día** cualquier ACL con `sync_url` no nulo. Siempre en modo `agregar`, nunca `reemplazar`: si sumaste dominios propios a mano sobre una categoría sincronizada, no se pierden en el próximo refresco. La contra documentada a propósito: si la fuente externa saca un dominio de su lista, acá queda pegado igual, porque solo se suma, nunca se resta.

`sync_url` también se puede fijar a mano en cualquier categoría vía `PUT /api/acls/{id}` (debe empezar con `https://`; una cadena vacía la desconecta) — no está atado únicamente al preset de HaGeZi.

---

## Reglas de Acceso

### Listar reglas
```http
GET /api/access-rules/
Authorization: Bearer <token>
```

### Crear regla
```http
POST /api/access-rules/
Authorization: Bearer <token>
Content-Type: application/json

{
  "action": "deny",
  "acl_names": "redes_sociales",
  "order": 0,
  "description": "Bloquear redes sociales",
  "enabled": true
}
```

`acl_names` se valida contra las ACLs y grupos que existen de verdad; una regla que cite un nombre inexistente se rechaza con `400` antes de guardarse.

### Reordenar reglas
```http
PUT /api/access-rules/reorder
Authorization: Bearer <token>
Content-Type: application/json

{
  "rule_ids": [3, 1, 2, 5, 4]
}
```

### Actualizar regla
```http
PUT /api/access-rules/{id}
Authorization: Bearer <token>
Content-Type: application/json

{
  "action": "allow",
  "acl_names": "localnet authenticated"
}
```

### Eliminar regla
```http
DELETE /api/access-rules/{id}
Authorization: Bearer <token>
```

---

## Delay Pools

### Listar delay pools
```http
GET /api/delay-pools/
Authorization: Bearer <token>
```

### Crear delay pool
```http
POST /api/delay-pools/
Authorization: Bearer <token>
Content-Type: application/json

{
  "pool_class": 2,
  "parameters": "64000/64000 64000/32000",
  "acl_name": "",
  "description": "64KB/s global, 32KB/s por usuario",
  "enabled": true
}
```

### Actualizar delay pool
```http
PUT /api/delay-pools/{id}
Authorization: Bearer <token>
Content-Type: application/json

{
  "parameters": "128000/128000 128000/64000",
  "enabled": true
}
```

### Eliminar delay pool
```http
DELETE /api/delay-pools/{id}
Authorization: Bearer <token>
```

---

## Búsqueda de referencias

Un único término de búsqueda contra ACLs/categorías, Reglas de acceso, Grupos y Delay Pools a la vez — responde preguntas del tipo "¿por qué está bloqueado facebook.com?" o "¿puedo borrar esta ACL sin romper nada?" sin abrir página por página.

### Buscar

```http
GET /api/search/references?q=facebook
Authorization: Bearer <token>
```

Busca `q` (sin distinguir mayúsculas, mínimo 1 carácter) en nombre/valor/descripción de ACLs, en las ACLs referenciadas y la descripción de cada regla, en nombre/descripción/miembros de grupos, y en descripción/ACL asociada de delay pools. Hasta 50 resultados por categoría.

```json
{
  "acls": [
    {"id": 12, "name": "redes_sociales", "type": "dstdomain", "description": "Redes sociales más usadas", "is_category": true, "source": "inline"}
  ],
  "rules": [
    {"id": 5, "action": "deny", "acl_names": "redes_sociales", "order": 3, "description": null, "enabled": true}
  ],
  "groups": [
    {"id": 2, "name": "invitados", "description": "Red de invitados", "source": "local", "matched_member": null}
  ],
  "delay_pools": [
    {"id": 1, "description": "64KB/s para streaming", "acl_name": "redes_sociales", "pool_class": 2}
  ]
}
```

No busca **dentro** del contenido de una ACL tipo `file` (puede tener millones de líneas): ahí solo compara contra nombre, descripción o metadatos, igual que el resto del panel.

---

## Configuración de Squid

### Ver configuración
```http
GET /api/squid/settings
Authorization: Bearer <token>
```

### Actualizar un parámetro
```http
PUT /api/squid/settings
Authorization: Bearer <token>
Content-Type: application/json

{
  "key": "http_port",
  "value": "3129",
  "category": "network",
  "description": "Puerto de escucha del proxy"
}
```

### Probar servidores DNS
```http
POST /api/squid/dns/test
Authorization: Bearer <token>
Content-Type: application/json

{
  "servers": "8.8.8.8, 1.1.1.1"
}
```

Comprueba que los servidores DNS respondan de verdad **sin llegar a guardarlos ni aplicarlos** — permite verificar antes, en vez de descubrir que no responden recién cuando ya nadie puede navegar. Una lista vacía es válida: significa que Squid usará la resolución del sistema.

**Respuesta:**
```json
{
  "ok": true,
  "message": "Los 2 servidores responden correctamente."
}
```

### Aplicar cambios a Squid
```http
POST /api/squid/apply
Authorization: Bearer <token>
```

Genera la configuración, la **valida ejecutando `squid -k parse` dentro del contenedor de Squid** y solo si es válida la escribe y recarga. Si no es válida, no se toca nada y se devuelve el error exacto.

**Respuesta (éxito):**
```json
{
  "status": "ok",
  "message": "Squid reconfigurado: Squid reconfigurado correctamente",
  "needs_restart": false,
  "warnings": "",
  "config_preview": "# SquidManager ..."
}
```

**Respuesta (configuración inválida):**
```json
{
  "status": "error",
  "message": "Configuración inválida, no se ha aplicado nada:\nERROR: ACL not found: grupo_borrado"
}
```

### Estado de Squid
```http
GET /api/squid/status
Authorization: Bearer <token>
```

**Respuesta:**
```json
{
  "running": true,
  "state": "running",
  "pid": 1,
  "errors": []
}
```

### ¿Hay cambios sin aplicar?
```http
GET /api/squid/pending
Authorization: Bearer <token>
```

```json
{"dirty": true}
```

### Previsualizar squid.conf
```http
GET /api/squid/preview
Authorization: Bearer <token>
```

### Descargar certificado CA
```http
GET /api/squid/ca-cert
Authorization: Bearer <token>
```

Devuelve el certificado en formato `application/x-x509-ca-cert` (descargable).

### Instaladores del certificado

```http
GET /api/squid/ca-deploy/install-cert.bat
GET /api/squid/ca-deploy/deploy-gpo.ps1
GET /api/squid/ca-deploy/cert.mobileconfig
Authorization: Bearer <token>
```

Instalador para Windows (doble clic), script de despliegue por GPO, y perfil de configuración para iOS/macOS, todos con el certificado CA embebido.

---

## LDAP

### Ver configuración LDAP
```http
GET /api/ldap/config
Authorization: Bearer <token>
```

### Guardar configuración LDAP
```http
PUT /api/ldap/config
Authorization: Bearer <token>
Content-Type: application/json

{
  "server_url": "ldaps://dc.empresa.local:636",
  "bind_dn": "cn=admin,dc=empresa,dc=com",
  "bind_password": "mi_password",
  "search_base": "ou=users,dc=empresa,dc=com",
  "user_filter": "(uid=%s)",
  "sync_filter": "(objectClass=inetOrgPerson)",
  "enabled": false
}
```

`user_filter` busca a un usuario por su nombre al iniciar sesión; `sync_filter` busca a
todos los usuarios al sincronizar. Son campos independientes — antes `sync_filter` no
existía y el filtro de sincronización estaba fijo en el código al de Active Directory.

### Test de conexión LDAP
```http
POST /api/ldap/test
Authorization: Bearer <token>
Content-Type: application/json

{
  "server_url": "ldaps://dc.empresa.local:636",
  "bind_dn": "cn=admin,dc=empresa,dc=com",
  "bind_password": "mi_password",
  "search_base": "ou=users,dc=empresa,dc=com",
  "username": "usuario.test",
  "password": "password_usuario"
}
```

**Respuesta:**
```json
{
  "results": [
    {"step": "Conexión LDAP", "status": "ok", "detail": "Bind exitoso"},
    {"step": "Búsqueda de usuario", "status": "ok", "detail": "Usuario encontrado"},
    {"step": "Autenticación", "status": "ok", "detail": "Usuario autenticado"}
  ],
  "success": true
}
```

### Sincronizar usuarios LDAP
```http
POST /api/ldap/sync
Authorization: Bearer <token>
```

Importa usuarios del directorio (búsqueda paginada, 500 por página) filtrando por `sync_filter` (configurable — por defecto el de Active Directory, pero sirve cualquier filtro LDAPv3). Los nuevos se crean **habilitados** (deny-list): navegan de inmediato, hasta que se deshabilitan a mano desde `PATCH /api/proxy-users/{id}/toggle` o el equivalente LDAP.

```json
{"status": "ok", "synced": 143}
```

### Listar usuarios LDAP sincronizados
```http
GET /api/ldap/users?limit=1000&offset=0
Authorization: Bearer <token>
```

`limit` (1-5000, por defecto 1000) y `offset` (por defecto 0) son opcionales.

### Habilitar/deshabilitar un usuario LDAP
```http
PATCH /api/ldap/users/{id}/toggle
Authorization: Bearer <token>
```

Deshabilitar purga la caché de credenciales de Squid (afecta a todos los usuarios).

---

## Kerberos

Autenticación Negotiate (SPNEGO/Kerberos) contra Active Directory: inicio de sesión único, sin que el navegador pida credenciales. Ver [docs/kerberos.md](kerberos.md) para el procedimiento completo.

### Ver configuración
```http
GET /api/kerberos/config
Authorization: Bearer <token>
```

El keytab nunca se devuelve, solo si hay uno subido (`keytab_uploaded`).

### Guardar realm y FQDN
```http
PUT /api/kerberos/config
Authorization: Bearer <token>
Content-Type: application/json

{
  "enabled": true,
  "realm": "EMPRESA.COM",
  "proxy_fqdn": "proxy.empresa.com",
  "children": 10,
  "startup": null,
  "idle": null,
  "strip_realm": false
}
```

`children` (procesos del helper, 1-64, default 10), `startup` e `idle`
(opcionales, `null` deja que Squid decida solo — ver `auth_param negotiate
children N startup=S idle=I` en [kerberos.md](kerberos.md#ajustes-avanzados-del-helper))
y `strip_realm` (flag `-r` de `negotiate_kerberos_auth`: sin él, el usuario
llega a logs/ACLs como `user@REALM`; con él, solo `user`). `startup`/`idle`,
si se definen, no pueden superar `children` — se rechaza con 400.

El keytab se sube aparte (endpoint de abajo). No se comprueba aquí que el keytab funcione de verdad — eso solo se sabe cuando un cliente real presenta un ticket; al aplicar se valida al menos que el archivo tenga forma de keytab.

### Descargar el script de preparación del AD
```http
GET /api/kerberos/ad-setup-script
Authorization: Bearer <token>
```

Devuelve un `.zip` con un script de PowerShell (para correr en el Active Directory del cliente, no en el servidor de SquidManager) y un lanzador `.cmd` — Windows bloquea por defecto cualquier `.ps1` sin firma digital, el `.cmd` lo evita sin cambiar la política de ejecución del sistema. Requiere haber guardado antes realm y FQDN (`400` si faltan). No incluye ninguna contraseña ni credencial: la cuenta de servicio y el keytab se generan en el propio AD al correr el script.

### Subir el keytab
```http
POST /api/kerberos/keytab
Authorization: Bearer <token>
Content-Type: multipart/form-data

file: squidmanager.keytab
```

Límite 256 KB. SquidManager no genera este archivo ni pide credenciales de dominio — crear la cuenta de equipo en el AD es una operación que hace el propio cliente, fuera del panel.

### Quitar el keytab
```http
DELETE /api/kerberos/keytab
Authorization: Bearer <token>
```

Kerberos deja de ofrecerse al pulsar «Aplicar cambios».

---

## Proxy padre

Salida a Internet a través de otro proxy (encadenado), con credenciales fijas o reenviando las del cliente (`passthru`) hacia un padre que exige Digest, NTLM o Negotiate. Ver [docs/proxy-padre.md](proxy-padre.md).

### Ver configuración
```http
GET /api/parent-proxy/config
Authorization: Bearer <token>
```

La contraseña viaja enmascarada (`***`) si ya hay una guardada — igual que el bind de LDAP.

### Guardar configuración
```http
PUT /api/parent-proxy/config
Authorization: Bearer <token>
Content-Type: application/json

{
  "enabled": true,
  "host": "padre.empresa.com",
  "port": 3128,
  "username": "usuario",
  "password": "contraseña",
  "never_direct": true,
  "direct_domains": "",
  "ca_cert": "",
  "auth_method": "fixed"
}
```

`auth_method`: `fixed` (usuario/contraseña propios, solo Basic) o `passthru` (reenvía las credenciales del cliente tal cual — la única forma de llegar a un padre que exige Digest/NTLM/Negotiate). Enviar `password: "***"` conserva la que ya había guardada. No se comprueba aquí que el padre responda — eso se hace al aplicar. No se puede desactivar con el esquema de autenticación del proxy en `none` (dependencia real: ese esquema depende de que exista un padre habilitado, apagarlo dejaría el Squid abierto).

### Probar sin guardar
```http
POST /api/parent-proxy/test
Authorization: Bearer <token>
Content-Type: application/json

{"host": "padre.empresa.com", "port": 3128, "username": "usuario", "password": "contraseña"}
```

```json
{"ok": true, "message": "Conexión exitosa"}
```

---

## Backup, Restore y Migración

### Exportar configuración a JSON
```http
GET /api/backup/export
Authorization: Bearer <token>
```

Descarga un `.json` con settings, ACLs, reglas, usuarios del proxy (sin contraseñas), delay pools, grupos y sus miembros, usuarios LDAP y la configuración LDAP (sin la contraseña de bind). Requiere rol de escritura (no lo pueden usar cuentas de solo lectura).

### Restaurar desde un backup
```http
POST /api/backup/restore
Authorization: Bearer <token>
Content-Type: multipart/form-data

file: squidmanager-backup-20260822-100000.json
```

Los usuarios del proxy se restauran deshabilitados y sin contraseña; hay que resetearles la contraseña tras restaurar. Grupos y usuarios LDAP se restauran antes que las reglas, para que ninguna quede apuntando a un nombre inexistente. Límite de subida: 8 MB.

### Ver el squid.conf generado
```http
GET /api/squid/preview
Authorization: Bearer <token>
```

Devuelve el `squid.conf` que se generaría con la configuración actual, sin aplicarlo. (Antes este documento citaba `GET /api/backup/squid-conf`, que no existe.)

### Importar un squid.conf tradicional (analizar → aplicar)

Dos pasos, no uno: un `squid.conf` administrado a mano varía demasiado entre instalaciones (`include` de ACLs en archivos aparte, NTLM/AD, squidGuard, proxy padres con opciones propias...) como para que un import de un solo paso sea seguro. Primero se analiza sin escribir nada, después se aplica explícitamente lo ya revisado.

**1. Analizar:**
```http
POST /api/backup/analyze-squid-conf
Authorization: Bearer <token>
Content-Type: multipart/form-data

files: squid.conf
files: acls-bloqueadas.conf   (opcional, uno o más, hasta 20 archivos)
principal: squid.conf
```

`principal` es el nombre del archivo que hace de punto de entrada; el resto solo se usan si algún `include` los referencia por nombre. No escribe nada en la base — solo devuelve un informe y un `token` de corta duración para confirmar con `/apply-squid-import` sin volver a subir los archivos.

**Respuesta:**
```json
{
  "status": "ok",
  "token": "a1b2c3...",
  "resumen": { "acls_nuevas": 12, "reglas_nuevas": 8, "...": "..." },
  "acls": [{"name": "...", "type": "dstdomain", "value": "...", "estado": "importable", "motivo": null}],
  "reglas": [{"action": "deny", "acl_names": ["..."], "estado": "importable", "motivo": null}],
  "settings": [{"key": "...", "value": "..."}],
  "delay_pools": [{"pool_class": 2, "parameters": "..."}],
  "parent_proxy": {"host": "...", "port": 3128, "username": "...", "estado": "importable", "motivo": null},
  "no_soportadas": [{"directiva": "acl_uses_indirect_client", "archivo": "squid.conf", "linea": 42, "motivo": "..."}],
  "desconocidas": [{"directiva": "...", "archivo": "...", "linea": 0, "motivo": "..."}],
  "includes_faltantes": ["archivo-que-no-se-subio.conf"]
}
```

Cada ACL, regla y el proxy padre traen su propio `estado` (`importable` / `existe` / `no_soportada` / etc.) y `motivo` cuando no es directo. `no_soportadas` son directivas reconocidas pero que SquidManager no puede representar; `desconocidas` son directivas que el parser no reconoce en absoluto. Los usuarios (htpasswd) nunca se importan.

**2. Aplicar el análisis ya revisado:**
```http
POST /api/backup/apply-squid-import
Authorization: Bearer <token>
Content-Type: multipart/form-data

token: a1b2c3...
```

El token vive en memoria unos minutos y se consume al usarlo: no se puede aplicar el mismo análisis dos veces ni reutilizarlo más tarde (expira con `400` y hay que volver a analizar).

```json
{"status": "ok", "message": "Importación aplicada", "details": {"acls": 12, "reglas": 8, "settings": 3, "avisos": ["Revisa la configuración importada y pulsa «Aplicar cambios» para activarla."]}}
```

---

## Registros (logs)

### Consultar el access.log
```http
GET /api/logs/access?limit=100&offset=0&user=jperez&status=403&domain=facebook&denied=true
Authorization: Bearer <token>
```

Lee el fichero **desde el final**, sin cargarlo entero en memoria; con un tope de líneas examinadas por consulta.

| Parámetro | Default | Descripción |
|-----------|---------|-------------|
| `limit` | 100 | Máximo de entradas a devolver (1-1000) |
| `offset` | 0 | Offset para paginación |
| `user` | (todos) | Filtrar por usuario |
| `status` | (todos) | Filtrar por código de estado HTTP |
| `domain` | (todos) | Filtrar por dominio (coincidencia parcial) |
| `ip` | (todos) | Filtrar por IP de origen |
| `denied` | false | Solo entradas denegadas (401/403/407 o acción `DENIED`) |

### Estadísticas para los filtros
```http
GET /api/logs/stats
Authorization: Bearer <token>
```

Lista de usuarios, dominios y códigos de estado vistos recientemente, para poblar los desplegables del visor.

### Alertas de fuerza bruta
```http
GET /api/logs/security-alerts?minutes=10&threshold=5
Authorization: Bearer <token>
```

IPs con `threshold` o más respuestas `407` (credenciales inválidas o ausentes) en los últimos `minutes` minutos.

```json
{
  "window_minutes": 10,
  "threshold": 5,
  "alerts": [{"ip": "203.0.113.7", "failed_attempts": 12}],
  "total_suspicious_ips": 1
}
```

### Exportar logs
```http
GET /api/logs/export?format=csv&denied=true
Authorization: Bearer <token>
```

Mismos filtros que `/api/logs/access`, hasta 50.000 entradas. El parametro `format` elige el contenido del archivo:

| `format` | Contenido | Uso tipico |
|---|---|---|
| `csv` (default) | Tabla, una fila por entrada | Abrir en una planilla |
| `ndjson` | Un objeto JSON por linea | Ingesta generica en un SIEM |
| `raw` | La linea del access.log de Squid sin modificar | AWStats, SARG, modulos Squid de Splunk/ELK |

### Histórico de logs

Meses ya cerrados y consolidados en frío (`archive/historical/AAAA/MM/`), separado a propósito del resto de este router: no forman parte del polling del panel, se consultan solo cuando alguien abre la pestaña de histórico.

```http
GET /api/logs/historical/months
Authorization: Bearer <token>
```

Lista los meses con log consolidado, más nuevo primero, leyendo solo los `index.json` (nunca abre los `.gz` para armar este listado).

```http
GET /api/logs/historical/{year}/{month}
Authorization: Bearer <token>
```

El `index.json` precalculado de un mes concreto (usuarios, dominios, denegados). `404` si ese mes no tiene log consolidado.

```http
GET /api/logs/historical/{year}/{month}/entries?limit=100&offset=0&user=jperez&status=403&domain=facebook&denied=true
Authorization: Bearer <token>
```

Mismos filtros que `/api/logs/access`, pero sobre el `.gz` de ese mes. No cachea nada (un mes cerrado no cambia, y cada consulta ya es bajo demanda).

```http
GET /api/logs/historical/{year}/{month}/export?format=csv&denied=true
Authorization: Bearer <token>
```

Igual que `/api/logs/export` pero para un mes histórico completo, en streaming. Sin `raw`: para el formato nativo de Squid alcanza con el `.gz` consolidado directamente.

---

## Syslog externo

Reenvio continuo del access.log a un SIEM u otra herramienta externa, en formato RFC 3164 o RFC 5424, por UDP o TCP. Apagado por defecto: mientras `enabled` sea `false` no se manda nada. Un hilo de fondo relee esta configuracion cada pocos segundos, asi que activarlo, apagarlo o cambiar el destino no requiere reiniciar el backend.

### Consultar y guardar la configuracion
```http
GET /api/syslog/config
PUT /api/syslog/config
Authorization: Bearer <token>
```

```json
{
  "enabled": true,
  "host": "siem.empresa.com",
  "port": 514,
  "protocol": "udp",
  "rfc_format": "rfc3164",
  "facility": "local0",
  "log_format": "raw"
}
```

`protocol` acepta `udp`/`tcp`, `rfc_format` acepta `rfc3164`/`rfc5424`, `log_format` acepta `raw`/`ndjson` (mismo significado que en la exportacion). Habilitarlo (`enabled: true`) exige tener `host` seteado.

### Probar el destino
```http
POST /api/syslog/test
Authorization: Bearer <token>
```

Manda un mensaje de prueba con los datos del cuerpo de la peticion, sin necesidad de guardar la configuracion antes -- permite probar un destino nuevo sin activar el reenvio real. Por UDP no hay confirmacion de entrega: un "enviado" no garantiza que algo este escuchando del otro lado.

---

## Métricas

> Todos los endpoints de esta sección existen tambien bajo `/api/panel/`,
> que es la ruta que usa el panel web porque los bloqueadores de anuncios
> cortan las URL que contienen «metrics». Ver la nota del principio.

### Dashboard completo
```http
GET /api/metrics/dashboard
Authorization: Bearer <token>
```

Todo lo que necesita la pantalla de inicio en una sola llamada: tráfico, top usuarios,
top dominios, top bloqueados, top usuarios bloqueados, estado del sistema, línea temporal
y conexiones recientes.

Las estadísticas del contenedor (red, CPU, RAM) se leen directamente de los ficheros de
cgroup dentro de un único `docker exec`, no con `container.stats()` del SDK de Docker:
ese método fuerza dos muestreos separados por un segundo para calcular el delta de CPU, y
el dashboard lo llamaba dos veces por carga (tráfico y sistema). El endpoint pasó de
tardar 4-8 segundos a 20-70 ms, con una caché de 2 segundos para no repetir el `exec` si
varias tarjetas piden datos casi al mismo tiempo.

### Tráfico en tiempo real
```http
GET /api/metrics/traffic
Authorization: Bearer <token>
```

Bytes/s de subida y bajada leídos directamente de `/proc/net/dev` dentro del contenedor de Squid (no del access.log, que llega con retraso).

También incluye, calculado sobre los últimos 60 segundos del access.log:
- `cache_hit_ratio` (0-100, o `null` si no hubo ninguna petición cacheable en la ventana —
  no es lo mismo que 0%), `cache_hits`, `cache_misses`, `cache_bytes_saved`.
- `latency_avg_ms`, `latency_p50_ms`, `latency_p95_ms` — excluyen los túneles CONNECT
  (HTTPS), donde ese campo del log mide la duración de la conexión completa, no el tiempo
  de respuesta.

### Top usuarios por tráfico
```http
GET /api/metrics/top-users?limit=10
Authorization: Bearer <token>
```

### Top dominios
```http
GET /api/metrics/top-domains?limit=10&denied=false
Authorization: Bearer <token>
```

### Top usuarios con más peticiones denegadas
```http
GET /api/metrics/top-blocked-users?limit=10
Authorization: Bearer <token>
```

Cuenta peticiones denegadas (407/403) por usuario en las últimas 1.000 líneas del log —
**no** implica que la cuenta esté deshabilitada, solo que tuvo intentos denegados (pueden
ser por credenciales viejas cacheadas en el navegador, una política de grupo, o sí, una
cuenta deshabilitada). Cada fila se cruza contra el estado real de la cuenta:

```json
{
  "users": [
    {"user": "jperez", "blocked_requests": 12, "account_status": "enabled"},
    {"user": "mgomez", "blocked_requests": 3, "account_status": "disabled"}
  ],
  "anonymous_blocked": 340
}
```

`account_status` es `"enabled"`, `"disabled"` o `"unknown"` (la cuenta no existe ni local
ni en LDAP, por ejemplo si se borró después). `anonymous_blocked` cuenta las denegadas sin
usuario asociado — la mayoría es ruido de fondo del navegador (telemetría, sondas de
conectividad) que nunca llega a mandar credenciales.

### Métricas del sistema
```http
GET /api/metrics/system
Authorization: Bearer <token>
```

CPU, RAM y disco del contenedor de Squid.

### Línea temporal de tráfico
```http
GET /api/metrics/timeline
Authorization: Bearer <token>
```

Buffer de los últimos 5 minutos de tráfico, en puntos de 5 segundos.

### Conexiones recientes
```http
GET /api/metrics/connections?limit=20
Authorization: Bearer <token>
```

### Usuarios conectados ahora
```http
GET /api/metrics/usuarios-conectados
Authorization: Bearer <token>
```

Solo los nombres de usuario conectados ahora mismo (últimos 60 segundos de access.log). A propósito no reutiliza `/dashboard`: ese endpoint además calcula CPU/RAM, el timeline de tráfico, las últimas conexiones y las cuotas en riesgo, trabajo de sobra para algo que la página de Usuarios solo necesita para el filtro "Solo conectados ahora". Devuelve una lista simple:

```json
["jperez", "mgomez", "acastro"]
```

### IPs compartidas por varios usuarios
```http
GET /api/metrics/ips-compartidas?limit=10&ventana=24h
Authorization: Bearer <token>
```

IPs desde las que se autenticaron más de un usuario distinto (desde access.log) — indicio de un equipo compartido o un proxy/NAT intermedio. `ventana` acepta `1h`, `24h` o `7d`; sin ese parámetro usa las últimas 1.000 peticiones del log en vez de una ventana de tiempo. `desde`/`hasta` (timestamps Unix) acotan a un rango puntual en vez de una ventana relativa a ahora.

### Totales reales de Actividad de red
```http
GET /api/metrics/totales-actividad?ventana=24h
Authorization: Bearer <token>
```

Totales de **todos** los usuarios/dominios (no solo el top N que se muestra en pantalla) — los usa el panel para calcular el % de concentración y la fila "Total" de Actividad de red. Mismos parámetros de ventana/rango que el resto de esta sección.

### Exportar Actividad de red a PDF
```http
GET /api/metrics/actividad/export-pdf?ventana=24h
Authorization: Bearer <token>
```

Informe ejecutivo en PDF con los mismos datos que ya se ven en el panel (top usuarios/dominios/bloqueados + totales reales) — para adjuntar o imprimir sin depender de una captura de pantalla. Responde con `Content-Type: application/pdf` y `Content-Disposition: attachment`.

### Cuotas excedidas
```http
GET /api/metrics/cuotas-excedidas
Authorization: Bearer <token>
```

Cuotas de navegación (por usuario o por grupo) que ya llegaron o pasaron su límite — alimenta la pestaña "Cuota excedida" de Actividad de red. Ver también [Cuotas de navegación](#cuotas-de-navegación) y [Cuotas por grupo](#cuotas-por-grupo).

### Detalle de peticiones de un usuario o dominio
```http
GET /api/metrics/detalle?user=jperez&ventana=24h&limit=50
GET /api/metrics/detalle?domain=facebook.com&denied=true
Authorization: Bearer <token>
```

Drill-down desde un ranking de Actividad de red: hace falta `user` o `domain` (si no se manda ninguno, responde `[]`). `denied=true` filtra solo peticiones bloqueadas; `errors=true` filtra solo errores HTTP reales (4xx/5xx, sin contar 401/403/407, que son de autenticación del proxy, no errores del sitio).

### Tendencia de tráfico de un usuario o dominio
```http
GET /api/metrics/tendencia-trafico?user=jperez&ventana=7d&buckets=20
Authorization: Bearer <token>
```

Evolución en el tiempo (bytes/peticiones) de un usuario o dominio puntual, para el gráfico de Tendencias. Igual que `/detalle`, hace falta `user` o `domain`.

### Volumen por período
```http
GET /api/metrics/volumen-por-periodo?ventana=7d
Authorization: Bearer <token>
```

Volumen de tráfico en baldes que se adaptan a la ventana elegida (minutos, horas o días según corresponda), para el gráfico de Panorama. `ventana` acepta además `30d` (no disponible en el resto de los endpoints de esta sección).

### Latencia
```http
GET /api/metrics/latencia?limit=10&ventana=24h
Authorization: Bearer <token>
```

Latencia general (media, p50, p95) y los dominios más lentos, desde access.log.

### Errores HTTP
```http
GET /api/metrics/errores-http?limit=10&ventana=24h
Authorization: Bearer <token>
```

Códigos de error HTTP más frecuentes y qué dominios los generan, desde access.log.

### Anomalías recientes
```http
GET /api/metrics/anomalias-recientes?horas=24&limit=10
Authorization: Bearer <token>
```

Anomalías detectadas por reglas simples (`anomaly_service.py`) en las últimas `horas` — para el aviso del dashboard, aparte de lo que ya se haya mandado por email/Telegram si esos canales están configurados.

---

## Notificaciones

### Ver configuración
```http
GET /api/notifications/config
Authorization: Bearer <token>
```

Los secretos (contraseña SMTP, token de Telegram, contraseña XMPP) se devuelven como `smtp_password_set: true/false`, nunca en claro.

### Guardar configuración
```http
PUT /api/notifications/config
Authorization: Bearer <token>
Content-Type: application/json

{
  "email_enabled": true,
  "smtp_host": "smtp.miempresa.com",
  "smtp_port": 587,
  "smtp_user": "alertas@miempresa.com",
  "smtp_password": "...",
  "smtp_encryption": "starttls",
  "email_recipients": "admin@miempresa.com",
  "telegram_enabled": false,
  "xmpp_enabled": true,
  "xmpp_host": "xmpp.miempresa.local",
  "xmpp_port": 5222,
  "xmpp_jid": "squid@miempresa.local",
  "xmpp_password": "...",
  "xmpp_encryption": "starttls",
  "xmpp_verify_cert": true,
  "xmpp_recipients": "admin@miempresa.local, soporte@miempresa.local",
  "xmpp_room": "avisos@conference.miempresa.local",
  "notify_on_apply": true,
  "notify_on_security_alert": true
}
```

### Probar email
```http
POST /api/notifications/test-email
Authorization: Bearer <token>
Content-Type: application/json

{"smtp_host": "smtp.miempresa.com", "smtp_port": 587, "email_recipients": "admin@miempresa.com"}
```

### Probar Telegram
```http
POST /api/notifications/test-telegram
Authorization: Bearer <token>
Content-Type: application/json

{"telegram_bot_token": "...", "telegram_chat_id": "..."}
```

### Probar XMPP
```http
POST /api/notifications/test-xmpp
Authorization: Bearer <token>
Content-Type: application/json

{"xmpp_host": "xmpp.miempresa.local", "xmpp_port": 5222, "xmpp_jid": "squid@miempresa.local",
 "xmpp_password": "...", "xmpp_encryption": "starttls", "xmpp_verify_cert": true,
 "xmpp_recipients": "admin@miempresa.local", "xmpp_room": "avisos@conference.miempresa.local"}
```

Lo que falte (típicamente la contraseña ya guardada) se toma de la configuración guardada. Responde `{"ok": true|false, "message": "..."}`.
`xmpp_encryption` es `starttls` (por defecto), `ssl` o `none`. La contraseña se guarda cifrada y nunca se devuelve (`xmpp_password_set`).

---

## Administradores

Solo accesible para cuentas con rol `superadmin`, salvo el cambio de la propia contraseña.

### Listar administradores
```http
GET /api/admins/
Authorization: Bearer <token>
```

### Crear administrador
```http
POST /api/admins/
Authorization: Bearer <token>
Content-Type: application/json

{
  "username": "nuevo_admin",
  "password": "contraseña_de_10_caracteres_o_mas",
  "email": "admin2@miempresa.com",
  "role": "admin"
}
```

`role` es `superadmin`, `admin` o `viewer`. La cuenta se crea con el cambio de contraseña marcado como obligatorio.

### Cambiar la propia contraseña
```http
PUT /api/admins/change-password
Authorization: Bearer <token>
Content-Type: application/json

{"current_password": "actual", "new_password": "nueva_de_10_caracteres_o_mas"}
```

Invalida los tokens emitidos antes del cambio.

### Actualizar un administrador
```http
PUT /api/admins/{id}
Authorization: Bearer <token>
Content-Type: application/json

{"role": "viewer", "is_active": true}
```

El superadmin principal (`id=1`) no puede degradarse ni desactivarse. Nadie puede quitarse a sí mismo el rol de superadmin.

### Eliminar administrador
```http
DELETE /api/admins/{id}
Authorization: Bearer <token>
```

No se puede eliminar el superadmin principal ni la propia cuenta.

---

## Auditoría

### Listar log de auditoría
```http
GET /api/audit/?limit=100&offset=0&entity=proxy_user&action=create
Authorization: Bearer <token>
```

**Parámetros de query:**
| Parámetro | Default | Descripción |
|-----------|---------|-------------|
| `limit` | 100 | Número máximo de registros (1-500) |
| `offset` | 0 | Offset para paginación |
| `entity` | (todos) | Filtrar por entidad (proxy_user, acl, access_rule, admin, user_group, etc.) |
| `action` | (todos) | Filtrar por acción (create, update, delete, toggle, login, login_failed, reorder, restore, import, add_member, remove_member, reset_password, change_password) |

Además de los cambios de configuración, se registran los inicios de sesión (con éxito y fallidos) y la gestión de administradores, que antes no dejaba rastro.

### Estadísticas de auditoría
```http
GET /api/audit/stats
Authorization: Bearer <token>
```

**Respuesta:**
```json
{
  "total": 86,
  "by_entity": {
    "access_rule": 41,
    "acl": 25,
    "proxy_user": 12,
    "delay_pool": 8
  },
  "by_action": {
    "create": 30,
    "update": 15,
    "delete": 20,
    "toggle": 5
  }
}
```

---

## Asistente de IA

Responde preguntas sobre el uso del panel usando **solo la documentación del proyecto** como fuente por defecto (README + `docs/*.md` en español, nunca la base de datos ni la configuración real). Apagado por defecto, igual que LDAP/Kerberos/Syslog. Necesita dos API keys separadas: una de un proveedor de chat (para generar la respuesta) y una de Jina AI (para la búsqueda semántica por embeddings — sin ella no puede encontrar los fragmentos relevantes).

**Modo agéntico (fase 1, opcional):** con `agentic_enabled: true`, además de la documentación el asistente puede consultar el estado real del servidor (ACLs, reglas de acceso, grupos, ajustes generales, si hay cambios sin aplicar — nunca usuarios, dominios visitados, ni contenido de logs) y **proponer** cambios de configuración. Nunca los aplica por sí solo: arma una propuesta que el administrador confirma a mano en el panel, con el mismo endpoint que usaría sin el asistente de por medio (ver `ai_tools.py`). Solo disponible con `provider` `gemini`, `groq` o `nvidia_nim` (los que se confirmaron con tool-calling contra su documentación oficial) — con `ollama_cloud`, activar esto da `400`.

### Ver configuración
```http
GET /api/ai/config
Authorization: Bearer <token>
```

Las API keys nunca se devuelven en claro (`"***"` si ya hay una guardada). Incluye `fragmentos_indexados`, para saber si hace falta (re)indexar.

### Guardar configuración
```http
PUT /api/ai/config
Authorization: Bearer <token>
Content-Type: application/json

{
  "enabled": true,
  "provider": "gemini",
  "api_key": "...",
  "embedding_api_key": "...",
  "chat_model": "gemini-2.0-flash",
  "embedding_model": "jina-embeddings-v3",
  "agentic_enabled": false
}
```

`provider`: `gemini`, `ollama_cloud`, `nvidia_nim` o `groq`. Enviar `api_key`/`embedding_api_key` como `"***"` conserva la que ya había guardada. Habilitar (`enabled: true`) exige tener las dos keys — sin la de Jina, `400`. `agentic_enabled: true` con `provider: "ollama_cloud"` también da `400`.

### Probar una API key de proveedor
```http
POST /api/ai/probar-proveedor
Authorization: Bearer <token>
Content-Type: application/json

{"provider": "gemini", "api_key": "..."}
```

No toca la configuración guardada: solo prueba la key y devuelve los modelos disponibles, para elegir de una lista real en vez de escribir un nombre a mano y enterarse recién al preguntar si existe.

```json
{"status": "ok", "modelos": ["gemini-2.0-flash", "gemini-2.0-pro"]}
```

### Probar la key de Jina AI (embeddings)
```http
POST /api/ai/probar-embeddings
Authorization: Bearer <token>
Content-Type: application/json

{"api_key": "..."}
```

Pide un embedding mínimo sin guardar nada.

```json
{"status": "ok", "dimensiones": 1024}
```

### Reindexar la documentación
```http
POST /api/ai/reindexar
Authorization: Bearer <token>
```

Vuelve a indexar toda la documentación desde cero (README + `docs/*.md`, sin las traducciones `.en.md`/`.pt.md`). Bloqueante — una llamada de red por fragmento a Jina AI — se corre en un threadpool para no congelar el panel mientras dura. Hay que correrlo a mano después de cualquier cambio en la documentación: no hay reindexado automático.

```json
{"status": "ok", "fragmentos": 214, "archivos": 19, "saltados": 0}
```

### Preguntar
```http
POST /api/ai/preguntar
Authorization: Bearer <token>
Content-Type: application/json

{"pregunta": "¿Cómo habilito la carga masiva de dominios?"}
```

Cualquier admin puede preguntar, incluida una cuenta de solo lectura: en modo normal es una consulta de lectura sobre documentación; en modo agéntico también puede leer el estado real (mismos datos a los que un viewer ya tiene acceso por otras páginas) y proponer cambios -nunca aplicarlos-, así que tampoco requiere permisos de escritura. `400` si el asistente no está activado.

```json
{
  "respuesta": "Subí un archivo con un dominio por línea desde...",
  "fuentes": [
    {"archivo": "README.md", "seccion": "Gestión de proxy"},
    {"archivo": "docs/api-reference.md", "seccion": "ACLs"}
  ]
}
```

`fuentes` son los fragmentos de documentación que se usaron para armar la respuesta — sirve para verificar de dónde salió, no es una alucinación sin base. Vacío si la pregunta se respondió con el modo agéntico en vez de con documentación.

**En modo agéntico**, la respuesta suma dos campos más:

```json
{
  "respuesta": "Tenés 12 ACLs configuradas, ninguna deshabilitada...",
  "fuentes": [],
  "herramientas_usadas": ["listar_acls"],
  "propuesta": null
}
```

Si el asistente propuso un cambio (por ejemplo, crear una ACL), `propuesta` trae `{"accion": "proponer_crear_acl", "argumentos": {...}}` — el frontend la muestra como una tarjeta con "Aplicar"/"Descartar"; "Aplicar" llama al endpoint normal de creación ([`POST /api/acls/`](#crear-acl)) con esos mismos argumentos, con la misma validación y auditoría de siempre. Este endpoint nunca ejecuta la propuesta por sí mismo.

---

## Actualizaciones

Comprueba si hay una versión nueva de SquidManager en GitHub y permite aprobarla —de inmediato o programada— sin salir del panel. Disponible en instalación nativa y en Docker (ver `es_nativo` más abajo). El panel nunca ejecuta la actualización en sí: solo puede aprobarla; quién la aplica de verdad y con qué permisos está explicado en [docs/actualizaciones-automaticas.md](actualizaciones-automaticas.md). Única diferencia real entre los dos modos: en nativo, aprobar "ahora" adelanta el chequeo del temporizador al instante (vía sudo); en Docker, el backend no tiene forma de tocar systemd desde dentro del contenedor, así que el temporizador del host (`squidmanager-docker-autoupdate.timer`) la nota sola en su próximo ciclo (hasta 1 minuto).

### Ver el estado

```http
GET /api/update/estado
Authorization: Bearer <token>
```

Cualquier admin puede consultarlo, incluida una cuenta de solo lectura.

```json
{
  "es_nativo": true,
  "version_actual": "0.23.0",
  "check_enabled": true,
  "check": {
    "last_checked_at": "2026-09-09T12:00:00Z",
    "local_commit": "abc1234",
    "remote_commit": "def5678",
    "update_available": true,
    "commits": [{"sha": "def5678", "message": "fix: ..."}],
    "last_check_error": null
  },
  "request": {"approved": false, "scheduled_at": null, "requested_by": null, "requested_at": null, "atrasada": false},
  "apply": {"status": null, "started_at": null, "finished_at": null, "commit": null, "log_tail": null}
}
```

`apply.status` es `null`, `"running"`, `"verificando"` (la unidad ya no está activa pero el temporizador todavía no confirmó el resultado), `"ok"` o `"error"`. `request.atrasada` en `true` significa que una aprobación lleva más de 3 minutos sin que el temporizador la haya tomado — señal de que algo no anda bien en el servidor.

### Forzar una comprobación contra GitHub

```http
POST /api/update/comprobar
Authorization: Bearer <token>
```

Solo superadmin. `400` si la instalación no es nativa.

### Activar/desactivar la comprobación automática (cada 6 h)

```http
PUT /api/update/config
Authorization: Bearer <token>
Content-Type: application/json

{"check_enabled": false}
```

Solo superadmin.

### Aprobar una actualización

```http
POST /api/update/aprobar
Authorization: Bearer <token>
Content-Type: application/json

{"scheduled_at": null}
```

Solo superadmin. `scheduled_at` en `null` (o ausente) equivale a "ahora": queda aprobada y además se dispara al instante el chequeo que la aplica, sin esperar al temporizador. Con una fecha/hora futura (ISO 8601), queda programada — se rechaza con `400` si esa fecha ya pasó (con 30 s de margen, para no rechazar la propia opción "ahora" por la latencia normal de la petición). `400` también si ya hay una actualización en curso.

### Cancelar una aprobación pendiente

```http
POST /api/update/cancelar
Authorization: Bearer <token>
```

Solo superadmin. `400` si la actualización ya está en curso (ya no se puede cancelar).

---

## Contacto

Formulario de soporte del panel (Ayuda > Contacto) — reporta errores o sugerencias sobre **SquidManager mismo**, no es un canal de soporte del proxy de la red del admin.

### Enviar un mensaje

```http
POST /api/contact
Authorization: Bearer <token>
Content-Type: application/json

{
  "categoria": "error",
  "mensaje": "El botón de exportar PDF no responde en Firefox.",
  "email_respuesta": "admin@empresa.com"
}
```

`categoria` es `error`, `sugerencia` u `otro` (cualquier otro valor se guarda como `otro`). `email_respuesta` es opcional. El mensaje siempre se guarda en la base de datos; el envío por email es best-effort, usando el SMTP que ya esté configurado en Notificaciones — si no hay SMTP configurado o falla el envío, el mensaje igual queda guardado.

```json
{"guardado": true, "enviado_por_email": true, "detalle": "Enviado correctamente"}
```

---

## Estadísticas de caché

### Ver estadísticas

```http
GET /api/cache-manager/stats
Authorization: Bearer <token>
```

Cualquier admin (es de solo lectura). Lee y parsea el Cache Manager de Squid
(`mgr:info` + `mgr:storedir`) — nunca un reporte arbitrario: solo estos dos,
fijos en el backend. En modo Docker la consulta se hace dentro del propio
contenedor de Squid (no por red desde el backend), para no tener que abrir el
Cache Manager a la red interna de Docker.

**Respuesta:**
```json
{
  "info": {
    "version": "6.14",
    "uptime_segundos": 5258.8,
    "hits_peticiones_5min": 0.0,
    "hits_peticiones_60min": 0.0,
    "hits_bytes_5min": 100.0,
    "hits_bytes_60min": 100.0,
    "hits_memoria_5min": 0.0,
    "hits_memoria_60min": 0.0,
    "hits_disco_5min": 0.0,
    "hits_disco_60min": 0.0,
    "swap_size_kb": 8.0,
    "swap_capacidad_pct": 0.0,
    "mem_size_kb": 216.0,
    "objeto_medio_kb": 4.0,
    "ratio_fallos": 0.0,
    "clientes_activos": 1,
    "peticiones_recibidas": 4
  },
  "storedir": {
    "entradas": 55,
    "tamano_maximo_kb": 2097152.0,
    "tamano_actual_kb": 8.0,
    "capacidad_pct": 0.0
  },
  "errores": []
}
```

Si Squid no responde, `info` o `storedir` quedan en `null` y el motivo aparece
en `errores` — el que sí respondió no se pierde por el que falló.

### Conexiones activas ahora

```http
GET /api/cache-manager/active-connections
Authorization: Bearer <token>
```

A diferencia de todo lo demás en el panel (que sale de `access.log`, y solo existe una vez que una petición *terminó*), esto lee `mgr:client_list` — la cuenta de conexiones que Squid tiene **abiertas en este instante**, directo de su memoria.

**Respuesta:**
```json
{
  "clientes": [
    {"address": "127.0.0.1", "name": "localhost", "conexiones_activas": 1, "icp_requests": 0, "http_requests": 1},
    {"address": "172.30.36.1", "name": null, "conexiones_activas": 2, "icp_requests": 0, "http_requests": 126}
  ],
  "total_conexiones": 3
}
```

Si Squid no responde, `clientes` viene vacío y aparece un campo `"error"` con el motivo (no lanza un error HTTP).

## Red

### Terminar la conexión activa de un cliente

```http
POST /api/network/disconnect
Authorization: Bearer <token>
Content-Type: application/json

{
  "ip": "192.168.1.50"
}
```

Corta las conexiones TCP que ese cliente tenga **ya abiertas** contra Squid ahora mismo, vía `conntrack -D -s <ip>`. No es una operación de Squid — no hay forma de pedirle esto a Squid directamente (confirmado contra la lista squid-users) — y **no bloquea peticiones futuras**: para eso hace falta además deshabilitar al usuario ([`PATCH /api/proxy-users/{id}/toggle`](#activardesactivar-usuario)) o una regla de acceso que lo excluya.

**Respuesta:**
```json
{"status": "ok", "message": "Conexiones de 192.168.1.50 terminadas"}
```

Si no había ninguna conexión abierta de esa IP, también responde `status: "ok"` (no es un error, solo no había nada que cortar).

**Solo funciona en instalación nativa.** En modo Docker devuelve un 500 explicando por qué: la imagen de Squid no trae `conntrack` instalado, y el contenedor no corre con la capacidad `NET_ADMIN` que hace falta para que `conntrack -D` borre de verdad una entrada de la tabla de conexiones del kernel.

## Monitoreo centralizado

Ver un vistazo del tráfico, usuarios activos, CPU y memoria de **este servidor y de otras instancias de SquidManager** ("nodos") en una sola pantalla, sin sincronizar nada entre ellos.

Cada nodo se consulta con el login normal de ese panel remoto (`POST /api/auth/login`, ver [Autenticación](#autenticación)) usando una cuenta que ya exista ahí — **recomendado: una cuenta con rol `viewer`** (solo lectura) dedicada a esto, nunca la de un admin humano. No hace falta ningún mecanismo de token nuevo ni ningún cambio en Squid: cualquier instancia de SquidManager ya sabe ser "nodo" de otra con solo crearle esa cuenta.

### Listar nodos configurados

```http
GET /api/central/nodes
Authorization: Bearer <token>
```

La contraseña siempre viaja enmascarada como `"***"`.

### Agregar un nodo

```http
POST /api/central/nodes
Authorization: Bearer <token>
Content-Type: application/json

{
  "name": "Sucursal Norte",
  "url": "https://10.0.0.5:8443",
  "username": "monitor_viewer",
  "password": "...",
  "enabled": true
}
```

`url` debe empezar con `http://` o `https://`. La contraseña se guarda cifrada en reposo (mismo mecanismo que la contraseña de bind de LDAP, la de SMTP, etc.).

### Editar / eliminar un nodo

```http
PUT /api/central/nodes/{id}
DELETE /api/central/nodes/{id}
```

En `PUT`, mandar `"password": "***"` (o simplemente omitir el campo) conserva la contraseña ya guardada.

### Probar credenciales antes de guardar

```http
POST /api/central/test
Authorization: Bearer <token>
Content-Type: application/json

{"url": "https://10.0.0.5:8443", "username": "monitor_viewer", "password": "..."}
```

Hace el login + un `GET /api/metrics/dashboard` de prueba contra ese nodo, sin necesidad de haberlo guardado antes (mismo patrón que `POST /api/ldap/test`). Responde `{"status": "ok", ...}` o `{"status": "error", "message": "..."}` — nunca falla con un error HTTP, el resultado de la prueba siempre viaja en el cuerpo.

### El dashboard combinado

```http
GET /api/central/dashboard
Authorization: Bearer <token>
```

Devuelve el dashboard de este servidor (`GET /api/metrics/dashboard`) más el de cada nodo habilitado, en una sola llamada:

```json
{
  "nodes": [
    {"id": null, "name": "Este servidor", "url": null, "status": "ok", "data": { "...": "..." }},
    {"id": 3, "name": "Sucursal Norte", "url": "https://10.0.0.5:8443", "status": "ok", "data": { "...": "..." }},
    {"id": 4, "name": "Sucursal Sur", "url": "https://10.0.0.9:8443", "status": "error", "message": "No se pudo conectar: ..."}
  ]
}
```

Un nodo caído, con credenciales rechazadas, o que no responde a tiempo (timeout de 6s) nunca hace fallar la llamada completa — aparece con `status: "error"` y un `message` explicando por qué, mientras los demás se muestran con normalidad.

### Sincronizar la configuración a un nodo

```http
POST /api/central/nodes/{id}/sync
Authorization: Bearer <token>
```

Envía la configuración de **este servidor** al nodo remoto, vía su propio `POST /api/backup/restore` (el mismo mecanismo que restaurar un archivo de backup descargado a mano, sin archivo intermedio) — **sobrescribe** la configuración del nodo. A diferencia del resto de este grupo de rutas (solo lectura), esto requiere que la cuenta guardada para el nodo tenga permisos de escritura ahí; una cuenta `viewer` (la recomendada para solo monitorear) se rechaza con un mensaje claro, no falla en silencio.

**Respuesta (éxito):**
```json
{"id": 3, "name": "Sucursal Norte", "url": "https://10.0.0.5:8443", "status": "ok", "data": {"status": "ok", "message": "Backup restaurado correctamente", "details": {"...": "..."}}}
```

**Respuesta (cuenta sin permisos de escritura):**
```json
{"id": 3, "name": "Sucursal Norte", "url": "https://10.0.0.5:8443", "status": "error", "message": "La cuenta guardada para este nodo no tiene permisos de escritura ahí"}
```

Igual que el resto de esta sección, nunca falla con un error HTTP salvo que el nodo no exista (404): el resultado de la sincronización siempre viaja en el cuerpo.

### Configuración del monitoreo centralizado

```http
GET /api/central/config
Authorization: Bearer <token>
```

Sin gate propio (a diferencia del resto de esta sección): hay que poder ver y prender el interruptor aunque el monitoreo esté deshabilitado.

```json
{"enabled": true, "monitorizar_hijos": true, "instance_id": "..."}
```

```http
PUT /api/central/config
Authorization: Bearer <token>
Content-Type: application/json

{"enabled": true, "monitorizar_hijos": true}
```

Dos interruptores independientes:
- `enabled`: gatea el lado **saliente** del feature -poder listar/crear/editar/borrar nodos propios, probarlos y sincronizarles la config. Apagado, esas rutas responden 403.
- `monitorizar_hijos`: decide si este servidor le presta sus propios nodos configurados a **su padre** (otro SquidManager que lo tenga a él como nodo). Que a este servidor lo monitoreen nunca depende de ninguno de los dos interruptores -alcanza con que la cuenta que guardó el padre siga siendo válida acá.

### Detalle de cualquier nodo del árbol (no solo un hijo directo)

```http
GET /api/central/nodes/detalle-por-ruta?ruta=7,1,1
Authorization: Bearer <token>
```

Top usuarios, top dominios y últimas conexiones de cualquier nodo del árbol, para el modal "Ver más". `ruta` es la lista de ids desde el hijo directo de quien pregunta hasta el nodo pedido: `7` es un hijo directo; `7,1,1` es un bisnieto (mi nodo 7, después su nodo 1, después el nodo 1 de ese).

Cada salto resuelve el primer id de la ruta con sus propias credenciales; si queda más ruta, se la reenvía tal cual a ese nodo, que hace lo mismo con la suya -este servidor nunca necesita las credenciales de nada más allá de sus propios nodos directos. Si `monitorizar_hijos` está apagado y la ruta pide reenviar hacia un nodo propio, responde 403.

### Alertas recientes de nodos

```http
GET /api/central/alertas-recientes?horas=24&limit=20
Authorization: Bearer <token>
```

Transiciones de estado ("nodo caído" / "nodo recuperado") notificadas en las últimas `horas`, para el aviso en Panel Central -aparte de lo que ya se haya mandado por email/Telegram si esos canales están configurados. Sin gate: alcanza con estar logueado para ver el historial.

## Otras rutas

Rutas que no tienen una sección propia arriba. La descripción es la del código; los parámetros y respuestas se ven en `/docs`
(OpenAPI) con `DEBUG=true`. `backend/tests/test_api_reference.py` falla si aparece una ruta que no figura en este documento.

| Ruta | Qué hace |
|---|---|
| `GET /api/acls/usage` | Dónde se usa cada ACL que está en uso: {nombre: [descripción de cada uso]}. |
| `GET /api/ai/proveedores` | Catálogo de proveedores de IA que se pueden elegir (más uno personalizado compatible con OpenAI). |
| `GET /api/audit/export` | Descarga el registro de auditoría con los mismos filtros de la pantalla (más un rango de fechas), en streaming: el historial puede tener cientos de miles de filas y no se carga entero en memoria. |
| `POST /api/auth/logout` | Cierra en el servidor todas las sesiones de la cuenta (auditoría 2026-12-24, ACC-3): antes el token seguía valiendo hasta caducar (8 h) aunque se pulsara «Salir». |
| `POST /api/backup/export-v2` | Crea un backup `.smbackup` completo de la configuración. |
| `POST /api/backup/restore-v2` | Restaura un `.smbackup`. |
| `GET /api/contact/info` | Datos técnicos NO sensibles de esta instalación (versión, modo de despliegue, versión de Squid, sistema operativo) para adjuntarlos a un reporte: quien da soporte siempre los pide primero. |
| `GET /api/delay-pools/presets` | Tipos de tráfico que se pueden elegir sin escribir expresiones regulares. |
| `GET /api/ldap/groups` | Busca los grupos existentes en el directorio (para autocompletar). |
| `POST /api/ldap/users/disable-missing` | Deshabilita a los usuarios LDAP que la última sincronización no encontró en el directorio. |
| `DELETE /api/logs/historical/{year}/{month}` | Borra un mes histórico entero. |
| `GET /api/metrics/actividad-serie` | Evolución en el tiempo propia de cada pestaña de Actividad de red. |
| `GET /api/metrics/panorama` | Panorama del servicio en 24h, 7d o 30d: indicadores con su comparación contra el periodo anterior, series, reparto de respuestas, rankings, quién crece o decrece y mapa de calor. |
| `GET /api/metrics/rendimiento-serie` | Latencia media y errores a lo largo del tiempo (Latencia y errores). |
| `GET /api/modules` | Estado de cada módulo, con su título y descripción. |
| `PUT /api/modules/{key}` | Enciende o apaga un módulo. |
| `POST /api/notifications/daily-report/send-now` | Manda el reporte diario ahora mismo (las últimas 24 h) para ver cómo queda. |
| `GET /api/notifications/estado` | Estado de cada canal (correo, Telegram, XMPP): último error, fallos seguidos y si está en pausa por fallar. |
| `POST /api/proxy-users/bulk` | Aplica una acción a varios usuarios de una vez (los seleccionados de la tabla de Usuarios, locales y LDAP mezclados). |
| `GET /api/proxy-users/export` | Lista de usuarios (locales y LDAP) en CSV o Excel. |
| `GET /api/proxy-users/import-template` | Plantilla con los encabezados y dos filas de ejemplo. |
| `PUT /api/self/change-password` | Cambia la contraseña con la que el usuario navega por el proxy. |
| `GET /api/self/dashboard` | Resumen de navegación del propio usuario: consumo por día, peticiones, bloqueos y cuota. |
| `GET /api/self/me` | Datos de la cuenta del usuario conectado. |
| `GET /api/smtp/config` | Obtener configuración SMTP (sin la contraseña completa). |
| `PUT /api/smtp/config` | Actualizar la configuración SMTP. |
| `POST /api/smtp/test` | Envía un correo de prueba con los datos del formulario (no hace falta guardar antes), al destinatario indicado. |
| `GET /api/squid/apply-progress` | En qué paso va el "Aplicar cambios" en curso, para que el panel pueda mostrar una barra de progreso mientras espera la respuesta de POST /apply. |
| `POST /api/squid/start` | Arranca Squid. |
| `GET /api/system/timezone` | Zona horaria configurada (o la del sistema) y la lista de zonas válidas. |
| `PUT /api/system/timezone` | Cambia la zona horaria con la que se cortan los días de cuotas, gráficos y exportaciones (administrador con escritura). |
| `GET /api/users/buscar` | Nombres de usuario (locales y LDAP) que contienen `q`, ordenados, hasta `limit`. |
| `GET /api/users/resumen` | Cuántos usuarios hay, sin descargarlos. |
