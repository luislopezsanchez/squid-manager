# Changelog — SquidManager

Todos los cambios notables de este proyecto se documentan aquí.
El formato está basado en [Keep a Changelog](https://keepachangelog.com/).

---

## [1.0.15] - 2026-12-28

Correcciones de la auditoría del 2026-12-24 y de la revisión externa del 2026-12-25. El detalle de cada hallazgo está en los
PR #2, #3, #12, #13, #14 y #15.

### Seguridad

- **Hallazgos altos de la auditoría (PR #2):** inyección en la configuración generada de Squid y en la importación de copias
  (INJ-1/2), dependencias fijadas con hashes (DEP-1/2), integridad de las copias de la base (DAT-1) y acciones de CI fijadas por
  commit (SUP-1).
- **Hallazgos medios y bajos de la auditoría (PR #3 y #12).**
- **SSRF:** las descargas de listas y categorías resuelven el destino, rechazan direcciones internas y conectan a la IP ya
  comprobada (PR #14).
- **LDAPS y SMTP verifican el certificado** del servidor por defecto (con opción de CA propia para LDAP) y el correo no se degrada
  a texto plano (PR #14).
- **Subida de keytab de Kerberos** limitada en tamaño (413 si se pasa) (PR #15).
- **Instalación por imágenes:** `install-imagenes.sh` descarga sus archivos de la versión pedida, no de `main`, y cada release
  publica `SHA256SUMS` para comprobarlos antes de ejecutarlos (PR #15).

### Corregido

- **Instalación nativa con Python 3.14:** dependencias actualizadas (pydantic 2.14) y el helper de autenticación funciona sin el
  módulo `crypt` (PR #15).
- **`reset-admin-password.sh` en la instalación nativa** volvía a fallar por no leer `DATABASE_URL` del `.env` (PR #15).
- **Certificado autofirmado de la instalación nativa:** ya no falla con nombres de equipo de más de 64 caracteres (PR #15).
- **Actualizaciones:** el aviso de nueva versión compara contra el repositorio de origen y nunca ofrece volver a una versión
  anterior a la instalada (PR #15).

### Calidad

- Archivos grandes divididos, ESLint en el frontend y dobles de prueba ordenados (PR #13).

---

## [1.0.14] - 2026-10-08

### Pruebas

- **Cobertura del backend 57 % → 65 %** (1351 pruebas), sin cambios en el producto. Nuevas pruebas contra una base SQLite en memoria
  con las tablas reales (consultas, filtros y borrados de verdad, sin PostgreSQL): backup y restauración heredada y v2 (72 % /
  84 %), usuarios del proxy (95 %: alta, edición, baja, acciones en bloque, exportar e importar), ACLs (93 %: alta, edición, uso,
  carga masiva por archivo, acciones en bloque) y LDAP con un servidor simulado (97 %: configuración, prueba, grupos,
  sincronización y ausentes). Incluyen los casos de archivos manipulados y entradas peligrosas. No destaparon fallos nuevos.

---

## [1.0.13] - 2026-10-08

### Corregido

- **Carga masiva de ACLs: las líneas con un comentario al final** (`192.168.17.104 # equipo de Juan`) se rechazaban enteras. Ahora
  se descarta el comentario y se usa la entrada. El comentario no se guarda.

---

## [1.0.12] - 2026-10-08

### Añadido

- **Carga masiva de ACLs desde archivo para más tipos que dominio.** «Cargar dominios» pasa a «Cargar lista» y admite
  `dstdomain`, `dstdom_regex`, `src`, `dst` (IP, red CIDR o con máscara, rango `a-b`; IPv4 e IPv6), `url_regex`, `urlpath_regex`
  (sin espacios y que compile) y `port` (puerto o rango). Cada línea se valida según el tipo; las inválidas se ignoran y se
  informan. Por encima de 200 entradas la ACL pasa a archivo, como con los dominios. Una categoría sigue siendo solo de dominio.
  El endpoint sigue siendo `POST /api/acls/bulk-domains` (el campo `dominios_importados` se mantiene por compatibilidad).
  Los regex se validan con el motor de Python: lo que Squid no entienda lo detecta `squid -k parse` al aplicar.

---

## [1.0.11] - 2026-10-08

Entrega del plan de mejoras de la auditoría completa (`docs/audits/2026-10-08-audit-full.md`).

### Añadido

- **Importación masiva de usuarios en segundo plano, con barra de progreso.** Hasta 20 000 filas por archivo (antes 5000): al
  confirmar, la importación corre en el servidor y el panel muestra el avance (calculando contraseñas / guardando); se puede cerrar
  la ventana. Solo una importación a la vez. La simulación estima cuánto tardará. Endpoint `GET /api/proxy-users/import/estado/{id}`.
- **Selectores de usuarios con búsqueda en el servidor** (Grupos, Cuotas, Delay pools) y conteos sin descargar (página LDAP): ya no
  se descargan miles de usuarios para autocompletar. Endpoints `GET /api/users/buscar` y `GET /api/users/resumen`.
- **Estado de cada canal de notificación** (correo, Telegram, XMPP) en la pantalla Notificaciones: último error y cuándo, y si el
  canal está en pausa. Tras 3 fallos seguidos un canal se pausa 5 minutos (los avisos se descartan en vez de acumular tareas
  bloqueadas); como máximo 2 envíos simultáneos por canal; una prueba correcta lo reactiva.
- **La sincronización con LDAP marca a los usuarios que ya no están en el directorio** («Ausente del directorio») sin borrarlos ni
  deshabilitarlos; el botón «Deshabilitar los ausentes» los deshabilita en bloque. Compara los nombres sin distinguir mayúsculas y
  no marca a nadie si el directorio no devolvió ninguna cuenta. Migración `0048`.
- **Ayuda integrada:** ACLs (filtros y acciones en bloque), Usuarios (importación y portal de autoservicio) y Módulos, en es/en/pt.
- **Pruebas del frontend** (Vitest, `npm test`): 12 pruebas de humo sobre las pantallas donde se escaparon fallos (carga de 11 000
  usuarios, filtros y acciones en bloque de ACLs, importación con progreso, formulario XMPP y estado de canales). Se ejecutan en CI.

### Corregido

- La restauración de copias del formato heredado responde **400** con un mensaje claro ante un archivo mal formado (antes 500) y
  deshace lo hecho. Marcada como obsoleta: las copias nuevas usan el formato v2.
- Dos traducciones duplicadas en `i18n_migracion.py` (las encontró el nuevo linter).

### Mantenimiento

- CI: nuevo paso de lint (`ruff check --select F`), informe de cobertura (informativo) y pruebas del frontend.
- Eliminados 24 imports sin uso; 6 scripts con permiso de ejecución en git.
- Aviso en el log si se arranca el backend con más de un proceso (`WEB_CONCURRENCY`).
- 22 pruebas nuevas de rutas del backend (usuarios, ACLs, LDAP, copias, notificaciones): suite 1187; cobertura 55 % → 57 %
  (`proxy_users` 20 → 42 %, `backup` 13 → 32 %, `ldap` 27 → 56 %, `acls` 35 → 50 %).

---

## [1.0.10] - 2026-10-08

### Seguridad

- **Contraseñas de más de 72 bytes rechazadas** (administradores, usuarios del proxy, autoservicio e importación): bcrypt las truncaba
  en silencio, así que dos contraseñas iguales en los primeros 72 bytes eran la misma. Los acentos cuentan como más de un byte. Las
  contraseñas ya guardadas siguen funcionando.
- **Inicio de sesión: retraso creciente y aviso.** Desde el 3.er intento fallido en un minuto contra una cuenta, cada respuesta
  tarda más (1, 2, 4, 8 s); al 5.º se envía una alerta de seguridad (correo/Telegram/XMPP) con la cuenta y la IP. Una contraseña
  correcta sigue entrando al instante.
- **Imagen LXC pública retirada de la documentación** (`backups/README.md`): contenía claves reales de la instalación de origen.

### Corregido

- **La lista de grupos LDAP se cortaba a 1000 sin avisar.** Ahora se devuelven todos (tope de 20 000, con aviso si se supera).
- **«Exportar logs» no avisaba de que el archivo era parcial** (máx. 50 000 registros). Ahora el nombre lleva `-parcial` y el
  panel muestra un aviso.
- **Importación de usuarios:** el mensaje del límite de 5000 filas explica cómo seguir y la simulación estima el tiempo que
  tardará en calcular las contraseñas.

### Pruebas

- 23 pruebas nuevas: sincronización y grupos de LDAP, exportación de logs, restauración heredada, importación y endurecimiento
  del acceso (suite: 1159).

---

## [1.0.9] - 2026-10-08

### Corregido

- **Con más de 1000 usuarios, el panel sólo mostraba los primeros 1000.** El servidor pagina los listados de usuarios locales y
  LDAP (1000 por defecto) y las pantallas no pedían el resto: los demás no aparecían en Usuarios, ni en las búsquedas, ni al
  elegir usuarios en Grupos, Cuotas y Delay pools, y el contador de la página LDAP se quedaba en 1000. La sincronización con LDAP
  siempre guardó a todos; era sólo la visualización. Ahora las pantallas piden todas las páginas.
- **La sincronización con LDAP es mucho más rápida con directorios grandes:** ya no consulta la base de datos una vez por
  usuario.

---

## [1.0.8] - 2026-10-08

### Añadido

- **ACLs: filtros y acciones en bloque.** La tabla de ACLs se puede filtrar por uso (en uso / sin uso) y por estado
  (activas / inactivas), además de la búsqueda. Cada fila tiene una casilla y la de la cabecera marca todas las que muestra el
  filtro; con alguna marcada aparece una barra para **activar, desactivar o eliminar** varias a la vez. El borrado en bloque
  respeta la regla de siempre: una ACL en uso por alguna regla no se borra y se informa cuál y por qué; el resto sí. Nuevo
  endpoint `POST /api/acls/bulk`.

---

## [1.0.7] - 2026-10-08

### Añadido

- **Notificaciones por XMPP (chat interno de la empresa).** Nuevo canal en **Notificaciones**, junto al correo y Telegram:
  los mismos avisos (aplicar cambios, alertas de seguridad, nodo caído, cuota agotada, accesos bloqueados…) llegan por chat a
  uno o varios usuarios y, si se quiere, a una sala de grupo. SquidManager **no instala ningún servidor de mensajería**: se
  conecta como cliente al servidor XMPP que la empresa ya tenga (Openfire, Prosody, ejabberd…). El administrador indica el
  servidor (IP o nombre) y el puerto, la cuenta emisora (JID) con su contraseña, el cifrado (STARTTLS, SSL/TLS o sin cifrar),
  si se verifica el certificado (para certificados propios), los destinatarios y la sala opcional, y tiene un botón de prueba.
  La contraseña se guarda cifrada en reposo y viaja cifrada en el backup. El envío corre en un hilo propio con tiempo máximo:
  un servidor de chat caído nunca bloquea el panel ni los otros canales. Funciona igual en Docker y en nativo (nueva
  dependencia de Python `slixmpp`, que la actualización instala sola). Migración `0047`. Verificado contra un servidor Prosody
  real (STARTTLS, SSL directo, sin cifrar, sala MUC, clave errónea, puerto cerrado, certificado propio).

---

## [1.0.6] - 2026-10-07

### Añadido

- **«Actualizar ahora» en Docker deja de depender de lo que haya instalado en el servidor: nuevo servicio `updater` en el
  `docker-compose.yml`.** Los últimos fallos tenían la misma raíz: el mecanismo dependía de un temporizador de systemd y de
  scripts en `/usr/local/lib/squidmanager` que solo creaban `install.sh` y `upgrade-docker.sh`, y que podían faltar sin que nada
  lo detectara (instalaciones hechas a mano o desde aaPanel, o con un instalador que fallaba). El servicio `updater` (contenedor
  `squidmgr-updater`) hace el mismo trabajo como un servicio más del stack, así que está en **cualquier despliegue que ejecute
  `docker compose up`**. La actualización la ejecuta un contenedor auxiliar desacoplado (el servicio se recrea a mitad de camino
  al reconstruir el stack), `upgrade-docker.sh` reconstruye en dos fases (si el servicio de actualización no se puede construir,
  el panel y el proxy se actualizan igualmente) y el temporizador del servidor se conserva como respaldo: cede el turno mientras
  el servicio esté vivo, toma el relevo si no, y un bloqueo evita aplicar una orden dos veces. Quien tenga una instalación Docker
  sin él solo necesita `git pull && docker compose up -d --build` (o `sudo bash upgrade-docker.sh`); el panel lo avisa con el
  comando exacto. Seguridad: el servicio monta el socket de Docker completo (mismo privilegio que ya tenía el temporizador del
  servidor); el backend no lo tiene, el servicio no publica puertos y sus scripts van dentro de su imagen. Ver
  `docs/actualizacion.md`, `docs/production.md` y `docs/project-log.md`.
- **Pruebas de extremo a extremo de la actualización desde el panel** (`tests/e2e/update_docker.sh`, `update_native.sh` y el
  flujo `.github/workflows/update-e2e.yml`): instalan desde cero con el instalador oficial en una máquina limpia, crean un commit
  nuevo y exigen que «Actualizar ahora» lo aplique (en Docker, además, uno que cambia la imagen del propio servicio). Es la
  prueba que habría detectado los fallos anteriores.

### Cambiado

- `install.sh`: el temporizador del servidor pasa a ser un respaldo cuya instalación ya no puede abortar el instalador.
- El panel (Sistema → Actualizaciones) habla del servicio de actualizaciones en Docker, no del temporizador.

## [1.0.5] - 2026-10-07

### Corregido

- **Una instalación Docker nueva no instalaba nunca el temporizador de actualizaciones, y «Actualizar ahora» no aplicaba nada.**
  El directorio `/usr/local/lib/squidmanager` solo lo creaba `install-nativo.sh`. En un servidor que nunca tuvo una instalación
  nativa, `install.sh` fallaba en el paso del temporizador (`install: cannot create regular file
  '/usr/local/lib/squidmanager/docker-autoupdate-check.sh': No such file or directory`), cortaba la instalación justo después de
  levantar los contenedores y no creaba el temporizador; y `upgrade-docker.sh` ocultaba ese mismo error (`2>/dev/null || true`)
  y dejaba un temporizador apuntando a un script inexistente. Ahora ambos crean el directorio, y `upgrade-docker.sh` avisa si algo
  falla en vez de ocultarlo. **Quien tenga una instalación Docker en esa situación** (el panel de la 1.0.4 en adelante lo avisa
  en Sistema → Actualizaciones) debe ejecutar una vez `sudo bash upgrade-docker.sh` desde la carpeta del proyecto; a partir de ahí
  las actualizaciones se aplican desde el panel. Documentado en `docs/actualizacion.md` y `docs/solucion-problemas.md`.

## [1.0.4] - 2026-10-07

### Corregido

- **«Actualizar ahora» no hacía nada en una instalación Docker desplegada a mano, y el panel no lo explicaba.** Si el servidor
  se instaló con `git clone` + `docker compose` (o desde un panel como aaPanel) en vez de con `install.sh`, el temporizador del
  host que recoge la orden de actualización nunca existió: el panel dejaba la orden aprobada, esperaba 3 minutos y entonces
  mandaba a revisar `systemctl status squidmanager-docker-autoupdate.timer`, una unidad que ni existía. Ahora el temporizador
  (Docker y nativo) anota la hora en `.update_heartbeat` en cada tic, y **Sistema → Actualizaciones** avisa de inmediato
  cuando no lo detecta (o dejó de responder), con el comando exacto para dejarlo funcionando en ese servidor
  (`sudo bash upgrade-docker.sh` o `upgrade-nativo.sh`, desde la carpeta del proyecto) y un mensaje claro si hay una orden
  atrasada. Documentado en `docs/actualizacion.md`.

## [1.0.3] - 2026-10-07

### Añadido

- **Portal de autoservicio para los usuarios locales del proxy.** Un usuario del proxy puede entrar al panel con su propio usuario y
  contraseña (la misma pantalla de acceso que los administradores) y ve una página suya, sin acceso a nada de administración:
  su consumo de datos por día (última semana o último mes), peticiones, peticiones bloqueadas, su cuota de navegación (usado, límite
  y cuándo se restablece), su correo y sus grupos. Desde ahí puede **cambiar su propia contraseña** cuando quiera (mínimo 10
  caracteres): se actualizan el panel, el htpasswd y el digest de Squid, se purga la caché de credenciales de Squid y se cierran
  sus sesiones abiertas. Antes solo podía cambiársela un administrador.
  - El token de un usuario del proxy lleva un tipo propio y la API de administración lo rechaza (también si su nombre coincide con el
    de un administrador); el de un administrador tampoco abre el portal. Cambiar la contraseña, deshabilitar o caducar la cuenta
    cierra la sesión del usuario. Todo se filtra por el usuario del token: la API no admite pedir los datos de otro.
  - Es un módulo nuevo en **Sistema → Módulos** («Portal de autoservicio de usuarios»), **apagado por defecto**: quien actualice no
    ve ningún cambio hasta que un superadministrador lo active. Al apagarlo, los usuarios dejan de poder entrar y sus sesiones
    abiertas se cierran. Los usuarios LDAP no entran por aquí.
  - El cambio de contraseña del usuario queda en la auditoría como «Cambio de contraseña (por el usuario)».

### Cambiado

- **No se pueden crear un administrador y un usuario del proxy con el mismo nombre** (sin distinguir mayúsculas): el alta de cada
  tipo, y la importación masiva de usuarios, rechazan el nombre si ya existe en el otro. Evita confusiones al iniciar sesión y en la
  auditoría. Las cuentas que ya compartieran nombre siguen funcionando como antes; restaurar un backup no aplica esta regla.

### Corregido

- **Panel central: un nodo respondía «403 al pedir el dashboard» si la cuenta guardada para monitorizarlo tenía la contraseña
  pendiente de cambiar.** Desde que la API exige cambiar la contraseña inicial (revisión de seguridad), una cuenta creada por un
  superadministrador (siempre «pendiente de cambio») no podía usarse para el monitoreo: el nodo contestaba 403 a todo salvo al cambio
  de contraseña. Ahora (1) el panel central explica la causa y qué hacer en vez del 403 genérico; (2) al crear un administrador hay una
  casilla «Pedir que cambie la contraseña en su primer acceso» (marcada por defecto; se desmarca para una cuenta de servicio como la de
  un nodo, que no puede cambiarla por sí misma) y la API admite `require_password_change`; (3) la ayuda del Panel central lo indica.
- **`install.sh` (y el paso manual de Docker) podía instalar una versión vieja.** Ejecutaba `docker compose up -d`, que **reutiliza
  las imágenes locales que ya existan con el mismo nombre** (`squid-manager-backend`, `-frontend`, `-squid`) en vez de construirlas:
  quien ya había instalado antes y volvía a instalar (o instalaba de nuevo tras quitar los contenedores, que no borra las imágenes)
  arrancaba el código antiguo aunque el repositorio estuviera al día. Ahora usa `docker compose up -d --build`, que reconstruye lo
  que haya cambiado (con la caché de capas es rápido si no cambió nada). Actualizado también en las guías de instalación.

## [1.0.2] - 2026-10-01

### Mejorado

- **Presentación del proyecto**: los README (es/en/pt) y la descripción del repositorio destacan lo que distingue a
  SquidManager (asistente de IA con modo agéntico, buscador de referencias, panel central, análisis, importación de un
  Squid existente conservando contraseñas, backup con vista previa…). El artículo de ayuda del **Asistente** estaba
  desactualizado (hablaba de dos claves y de reindexar a mano): ahora describe los proveedores a elegir, la búsqueda local
  y la indexación automática.

## [1.0.1] - 2026-10-01

### Corregido

- **La imagen de Squid podía morir con «Illegal instruction» al ejecutarse en un servidor distinto de donde se construyó.**
  El `configure` de Squid activa por defecto `-march=native` (optimiza para la CPU exacta del equipo que compila), así que
  una imagen construida en una máquina y usada en otra, o en una VM que anuncia mal su CPU, hacía fallar
  `security_file_certgen` y Squid no arrancaba. Lo detectó la prueba automática de las imágenes publicadas. Ahora se
  compila con `--disable-arch-native` (diferencia de rendimiento despreciable). Quien actualice una instalación Docker
  reconstruirá la imagen de Squid una vez (15-30 min).

### Cambiado

- **Licencia: de freeware a software libre (GNU AGPL-3.0 o posterior)**, con términos adicionales (sección 7) que
  exigen conservar la autoría «© Luis López Sánchez» y el crédito del panel, y reservan el nombre y el logo
  «SquidManager». Nuevos ficheros: `LICENSE` (AGPL completa + términos adicionales), `NOTICE` (autoría, origen del
  logo y del código, no afiliación con Squid), `TRADEMARK.md` (política de uso del nombre y el logo),
  `THIRD_PARTY_NOTICES.md` (todas las dependencias y sus licencias), `SECURITY.md`, `docs/privacidad.md` (qué sale de la
  instalación) y un certificado de origen (DCO) en `CONTRIBUTING.md`. README (es/en/pt), insignia y pantalla
  Contacto actualizados (licencia, enlace al código fuente, lista de terceros ampliada).
- **Las fuentes (Figtree y JetBrains Mono) se sirven desde el propio panel** (`/fonts`, licencia OFL) en vez de
  pedirlas a Google Fonts: abrir el panel ya no envía la IP del administrador a un tercero y la interfaz se ve igual en
  redes sin salida a Internet. La política de seguridad de nginx deja de permitir `fonts.googleapis.com` y `fonts.gstatic.com`.
- **El destino del formulario de Contacto es configurable** (`CONTACT_EMAIL` en el `.env`; por defecto, el autor; vacío =
  no enviar por correo). La pantalla Contacto muestra a dónde se envía. Se conserva al actualizar (también vacío).
- **Imágenes de Docker publicadas en ghcr.io** (`squid-manager-backend`, `-squid`, `-frontend`) y un instalador rápido,
  `install-imagenes.sh`: descarga las imágenes en vez de compilar (unos minutos en vez de 15-30). El flujo
  `.github/workflows/publicar-imagenes.yml` construye las imágenes, **prueba la instalación completa** y solo entonces
  publica `latest` y la etiqueta de versión. `docker-compose.images.yml` se genera de `docker-compose.yml`
  (`.github/scripts/generar_compose_imagenes.py`; un test comprueba que está al día). La pantalla Actualizaciones de una
  instalación hecha con imágenes (sin copia del código) explica que se actualiza con `docker compose pull` en vez de
  mostrar un aviso engañoso. Ver `docs/docker-imagenes.md`.
- `SquidManagerPro` → `SquidManager` en la página de error de Squid (metadato) y en el comentario del logrotate.

## [1.0.0] - 2026-10-01

Primera versión estable. Reúne todo el trabajo de la serie 0.25: instalación nativa sin Docker, actualización desde el
panel también en Docker, panel central, Asistente de IA, cuotas, notificaciones por correo y Telegram, backup v2,
instalación detrás de un proxy corporativo (Docker y nativa) y la revisión de seguridad de una auditoría externa. El
detalle de cada cambio está en las secciones siguientes.

> **Actualizar una instalación Docker anterior a 1.0.0 desde el panel:** esas versiones no traen el temporizador de
> actualización ni `git` dentro del contenedor, así que la primera actualización se hace a mano con
> `upgrade-docker.sh` (ver `docs/actualizacion.md`). Desde 1.0.0 se actualiza desde **Sistema → Actualizaciones**.

### Añadido

- **Instalación nativa detrás de un proxy corporativo.** `install-tras-proxy.sh --nativo` configura `apt` y `git`, prueba la salida real (apt, GitHub, PyPI y npm) antes de instalar, instala la CA corporativa si el proxy inspecciona HTTPS y guarda el proxy en `/etc/squidmanager/proxy.env` (solo root). Ese fichero lo leen `install-nativo.sh`, `upgrade-nativo.sh` y `autoupdate-check.sh` (como datos) y las unidades `squidmanager.service` y `squidmanager-autoupdate.service` (`EnvironmentFile`), de modo que la instalación, el panel y las actualizaciones programadas salen por el proxy. `install-nativo.sh` también guarda el proxy si se ejecuta con `sudo -E` y el proxy exportado. Documentado en `docs/instalacion-tras-proxy.md`, `docs/instalacion-nativa*.md`, `docs/actualizacion.md` y la ayuda de Actualizaciones.

### Seguridad (segunda ronda de la auditoría externa)

- Restaurar un backup v2 valida ahora las configuraciones de LDAP, proxy padre, Kerberos y Syslog (sin saltos de línea; realm/FQDN y espacios con las mismas reglas que sus pantallas); el restore heredado usa una lista cerrada de campos.
- El login tarda lo mismo con un usuario inexistente (no permite enumerar cuentas); la caducidad de un usuario del proxy se puede quitar; Contacto valida el email de respuesta y limita el envío; `install-tras-proxy.sh` lee `proxy.conf` como datos; los scripts de autoactualización ya no interpolan el log en Python; `pytest` pasa a `requirements-dev.txt`; sudoers del borrado histórico solo admite año y mes.
- Referencias a direcciones internas de las máquinas de prueba retiradas de comentarios y changelog. Estado completo en `docs/audits/2026-09-30-auditoria-externa.md`.

### Corregido (actualizar desde el panel en instalaciones Docker)

- **Las instalaciones Docker no podían actualizarse desde la web**. Tres causas, todas corregidas:
  1. El panel escribía la aprobación en `/app/.update_state.json`, **dentro del contenedor**, y el
     temporizador del servidor lo buscaba en el proyecto del servidor: nunca la veía. Ahora el estado
     vive en `.update_state.json` en la raíz del proyecto montado.
  2. `git` dentro del contenedor se negaba a leer el proyecto montado («dubious ownership»): el commit
     desplegado salía vacío y nunca se detectaba una actualización. La imagen ahora declara el
     proyecto como seguro.
  3. La actualización desde el panel usaba la rama «main» por defecto aunque la instalación siguiera
     otra (p. ej. pruebas), devolviendo el código atrás sobre una base de datos ya migrada. Ahora
      `docker-autoupdate-check.sh` y los `upgrade-*.sh` siguen la rama activa del checkout.
  4. Las instalaciones hechas con versiones anteriores no traían ni el temporizador ni `git`: la primera
     actualización a esta versión hay que hacerla **una vez a mano** (`sudo bash upgrade-docker.sh`);
     a partir de ahí se actualizan solas desde el panel.

### Seguridad (auditoría externa de 0.25.0)

Detalle y estado de cada hallazgo en `docs/audits/2026-09-30-auditoria-externa.md`.

- **El proxy ya no alcanza el propio servidor ni las direcciones de metadatos de la nube** (SSRF): se deniegan loopback y
  link-local; en Docker, Squid vive en su propia red, sin acceso al backend, la base de datos ni el proxy del socket de Docker.
- **La clave privada de la CA de SSL-bump deja de pertenecer al backend** (Docker).
- **Kerberos**: `realm` y FQDN validados (inyección en el script de PowerShell y en `squid.conf`); el script solo lo descarga quien puede escribir.
- **Secretos guardados** (SMTP, LDAP, nodos centrales): ya no se reenvían a otro servidor al «probar la conexión».
- La vista previa de `squid.conf` enmascara la contraseña del proxy padre; `ldap_helper.conf` rechaza saltos de línea; las ACL rechazan comillas.
- **Panel**: cabeceras de seguridad también en las páginas de la SPA; cuerpo máximo 2 MB salvo en las subidas; el límite de intentos de login
  ya no se salta falsificando `X-Forwarded-For`; la API exige cambiar la contraseña inicial antes de seguir; exportaciones sin inyección de fórmulas.
- **Actualización/instalación**: `pip` del instalador nativo como usuario de la app; los scripts de root no ejecutan el `.env`; el temporizador
  Docker usa una copia del script propiedad de root; `squid.conf` se escribe atómicamente.
- **Dependencias**: PyJWT 2.13.0 → 2.15.1 (13 CVE); `pip-audit` limpio.

### Mejorado (tercera revisión del usuario)

- **Correos de aviso con redacción natural**: «El administrador «admin» aplicó los cambios de
  configuración. Squid recargó la configuración sin cortar las conexiones activas.» (antes:
  «El admin admin aplicó cambios (reconfigure).»). Todos los avisos de cambios (usuarios, ACLs,
  reglas, aplicar) se reescribieron y se traducen al inglés y portugués, también en Telegram.
- **Acciones sobre varios usuarios** (habilitar, deshabilitar, eliminar, generar credenciales) y
  **asignación de cuotas** a uno o varios usuarios ahora avisan, una sola vez y con la lista.
- **Tablas en pantallas tamaño laptop**: Usuarios, Registros y el resto de tablas ya no cortan la
  última columna (relleno más compacto por debajo de 1536 px y desplazamiento horizontal si aun
  así no cabe).
- Los simuladores de tráfico de pruebas (`tools/trafico_sim*`) ya no se versionan.

### Mejorado (pruebas de instalación y actualización)

- **ACLs**: nueva columna «Uso» (En uso · N / Sin uso) con, al pasar el ratón, dónde se
  usa cada ACL (`GET /api/acls/usage`).
- **Instalación y actualización verificadas** en dos servidores limpios: instalación
  desde cero de la rama pruebas, e instalación de main actualizada a pruebas tanto desde el
  panel (Actualizaciones) como con `upgrade-nativo.sh`, conservando usuarios, ACLs y reglas.

### Corregido

- **Squid se caía en el primer «Aplicar cambios» de una instalación nueva**: la instalación
  arranca Squid sin `cache_dir` y el primer «Aplicar» lo añade; Squid no sabe crear el
  almacenamiento en disco con `-k reconfigure` y abortaba («assertion failed:
  store_swapout.cc»), dejando el proxy caído. Ahora, si cambia `cache_dir`, el panel
  reinicia Squid en vez de recargarlo.

### Mejorado (segunda revisión del usuario)

- **Avisos por correo con formato**: todas las notificaciones (cambios, alertas de
  seguridad, cuota agotada, sitios bloqueados, nodos, prueba) salen ahora como correo
  HTML con el mismo estilo que el reporte diario: franja de color según la gravedad,
  lo ocurrido en lenguaje natural, qué significa, qué conviene hacer y la fecha y
  hora en la zona horaria de la instalación; en el idioma del panel. El texto plano
  se sigue enviando para los clientes que no muestran HTML.
- **PDF de Actividad de red** con un equilibrio mejor: portada con indicadores,
  «Lo más destacado» en frases, y por sección una explicación de qué se mide, la
  tabla junto a su gráfica y una línea de lectura; con número de página.

### Corregido

- **Avisos emergentes que reaparecían** al escribir en un formulario (p. ej. SMTP):
  el contenedor de avisos se volvía a montar en cada render y repetía los últimos.

### Mejorado (revisión del usuario, tras probar las fases 0-10)

- **Actividad de red**: «IPs compartidas» y «Cuota excedida» muestran desde cuándo
  y hasta cuándo se vio cada caso, cuándo se agotó la cuota y cuándo se restablece
  (migración 0046, `quota_exceeded_at`). Cada pestaña tiene su propia gráfica de
  evolución (usuarios activos, sitios distintos, bloqueos, IPs compartidas) en lugar
  de repetir el tráfico, sin huecos que unan momentos lejanos con una recta
  (`GET /api/panel/actividad-serie`). El PDF se rehízo: todas las pestañas, sus
  gráficas, rango libre, zona horaria e idioma del panel.
- **Dashboard**: «Cuentas en un mismo equipo» indica desde/hasta cuándo se vio cada IP.
- **Latencia y errores** rediseñada: indicadores con color, latencia en el tiempo,
  histograma por rangos, tasa de error, 5xx frente a 4xx y errores en el tiempo.
- **Tendencias**: «quién cambió / qué cambió» ahora son barras divergentes
  (más que antes / menos que antes / nuevo) con el antes → ahora de cada fila.
- **Zona horaria** en Configuración: las cuotas se reinician a la medianoche de la
  zona elegida (no la del servidor), y los gráficos por día y el reporte diario
  la usan también.
- **Notificaciones**: nuevos avisos por correo/Telegram cuando un usuario agota su
  cuota y cuando insiste en sitios bloqueados (con el umbral configurable y los
  sitios a los que entró), y **reporte diario por correo** en HTML (resumen de 24 h:
  usuarios, sitios, datos, tops, bloqueados, cuotas, alertas). Solo se puede activar
  con SMTP configurado y un administrador con correo.
- **Backup y migración**: acepta también `.rar` y `.7z` (vía `bsdtar`, paquete
  `libarchive-tools`, ya añadido al instalador y al Dockerfile). Si los DNS del Squid
  de origen no responden desde este servidor, el informe avisa y ofrece no importarlos.
- **Ancho de banda**: la opción «Por equipo» se explica como «límite por dispositivo»,
  con ejemplos.
- **Registros**: «Terminar conexión» solo aparece si el cliente tiene conexiones abiertas.
- **Usuarios**: el buscador también encuentra por correo.

### Corregido

- **Asistente con Gemini**: error 400 «Role 'function' is not supported» en los
  modelos nuevos; la respuesta de las herramientas ahora va con rol `user`.

### Mejorado (Cierre — Fase 10 del plan de mejora)

- **Contacto rediseñado**: formulario más la ayuda rápida, los datos de tu
  instalación (con botón Copiar y opción de adjuntarlos al mensaje), y un bloque
  claro de copyright, licencia freeware y software de terceros
  (`GET /api/contact/info`).
- **Syslog**: cada *facility* se explica en el selector (se recomienda `local0`)
  y el backend rechaza valores inválidos.
- **Actualizaciones**: si el fichero de estado no es escribible por el rename
  atómico, se escribe en el sitio en vez de fallar.
- **Traducciones**: revisión completa (es/en/pt) de textos fijos en pantallas y
  de mensajes de error del backend con datos variables (plantillas dinámicas).
- **Documentación**: nuevo artículo «Módulos» y textos revisados.

### Mejorado (Asistente de IA — Fase 9 del plan de mejora)

- **Un solo proveedor, a elegir de una lista** (`GET /api/ai/proveedores`):
  Anthropic (Claude), OpenAI, Gemini, Groq, OpenRouter, DeepSeek, Mistral, NVIDIA
  NIM, Ollama Cloud, **Ollama en tu red** y **Personalizado (compatible con
  OpenAI, con URL y clave propias)**: vLLM, LM Studio, LiteLLM, Azure… Anthropic
  se habla por su API nativa (mensajes y herramientas). La clave es opcional para
  Ollama en la red y los servicios propios que no la piden (no se manda
  cabecera de autorización). «Probar conexión» lista los modelos reales del
  proveedor elegido. La URL de un proveedor propio se valida (http/https, sin
  usuario ni contraseña embebidos). Migración 0044 (`ai_config.base_url`).
- **Se acabó el segundo servicio (Jina AI)**: la búsqueda en la documentación es
  local, por texto completo de PostgreSQL (palabras de la pregunta unidas con OR,
  título con más peso, ranking por cobertura): instantánea y sin enviar la
  documentación a ningún tercero. Una instalación que ya tenía una clave de Jina
  sigue pudiendo usarla. El modo agéntico funciona con todos los proveedores
  salvo Ollama Cloud.
- **La documentación se indexa sola**: al arrancar y cada vez que cambia (tras
  actualizar), sin pulsar «Reindexar» ni necesitar ninguna clave. Ahora incluye la
  **Documentación del propio panel** (los 29 artículos de cada pantalla) y las
  versiones en inglés y portugués, y se busca en el idioma del panel (migración
  0045, `doc_chunks.idioma`, con el diccionario de texto completo de cada idioma);
  si en ese idioma hay pocos resultados se completa con el español y el modelo
  responde en el idioma de la pregunta. Se excluye la bitácora de desarrollo
  (`project-log.md`), cuyas secciones enormes ensuciaban los resultados.

### Añadido / Mejorado (backup, restauración y migración — Fase 8 del plan de mejora)

- **Backup formato 2 (`.smbackup`)**: pensado para que lo exportado, importado en
  OTRO SquidManager, lo deje idéntico. El formato anterior (JSON) perdía sin
  avisar los hashes de contraseña de los usuarios, el contenido de las listas
  de dominios, el proxy padre, Kerberos, syslog, SMTP, notificaciones, cuotas de
  grupo y los límites de ancho de banda nuevos. Ahora el export es **dirigido por
  tabla** (cada entidad declara sus columnas secretas y de estado; una columna
  nueva entra sola en el backup), empaquetado en un ZIP con `manifest.json`
  (versión, conteos y sha256 de cada parte: un archivo dañado se detecta),
  `config.json`, las listas grandes de dominios (`acl_lists/*.gz`) y, solo si se
  elige una contraseña de protección, `secrets.enc` (hashes de usuarios, claves de
  LDAP/SMTP/Telegram/IA y keytab) cifrado con Fernet y una clave derivada con
  scrypt. Sin contraseña no viaja ningún secreto. No viajan a propósito los
  administradores del panel, la auditoría, el consumo de cuotas ni el `instance_id`
  del Panel central.
- **Restaurar con vista previa y todo-o-nada** (`POST /api/backup/restore-v2`):
  «Revisar qué cambiaría» ejecuta el mismo camino que la restauración real dentro
  de una transacción y la deshace, así el informe (crear / actualizar / eliminar
  por tipo) es exactamente lo que pasaría. Dos modos: *dejar idéntico al backup*
  (elimina lo que no esté en él) y *combinar*. Validado de extremo a extremo:
  un backup con contraseña restaurado en una base vacía y exportado de nuevo dio
  un `config.json` idéntico y los mismos 174 hashes de usuarios y el mismo
  secreto de LDAP. Se siguen pudiendo restaurar los `.json` antiguos (con aviso).
- **Se quita la descarga de `squid.conf`**: solo se exportan backups de
  SquidManager.
- **Importar un Squid que no usa SquidManager, mucho más completo** (probado con la
  carpeta real de un Squid con 58 usuarios htpasswd, 22 htdigest y 7 listas de
  ACL): se sube el `squid.conf` con sus archivos (sueltos o en un `.zip` /
  `.tar.gz`) y las rutas del servidor de origen (`/etc/squid/lista`) se
  resuelven por nombre de archivo. Antes una ACL `src "/etc/squid/ip_moviles"` se
  importaba con la ruta como valor (rota). Ahora:
  - Las **listas de ACL en archivo** se leen (sin comentarios ni líneas vacías,
    conservando opciones como `-i`); las grandes de dominios pasan a ACL de archivo.
  - **Los usuarios conservan su contraseña**: se leen los htpasswd (bcrypt, Apache
    MD5 `$apr1$`, SHA-1, crypt DES/MD5/SHA) y los htdigest (HA1 del realm activo).
    El helper de autenticación (`squid/auth_helper.py`) ahora verifica esos
    formatos además de bcrypt. El esquema (Basic/Digest) y el realm se deducen del
    `squid.conf`; los usuarios sin credencial para ese esquema se importan
    DESHABILITADOS y se dice cuáles.
  - `acl x proxy_auth REQUIRED` se reconoce como la ACL integrada `authenticated`
    y las reglas que la usaban se reescriben (antes se perdían).
  - Los **puertos propios** añadidos a `Safe_ports` / `SSL_ports` (rsync, webmin…)
    se conservan en los ajustes `extra_safe_ports` / `extra_ssl_ports`.
  - `never_direct allow all` y `always_direct allow <dominios>` pasan al proxy
    padre (todo por el padre; dominios que van directo).
  - Las directivas se clasifican en tres cajones: importada, **conocida de Squid
    pero sin equivalente** (con el motivo) y desconocida de verdad; antes 19 de 19
    directivas de un squid.conf real salían como «no reconocidas».
  - El informe es traducible (es/en/pt) también en los mensajes con partes
    variables (`traducir_dinamico`).
- Dependencia nueva: ninguna (Recharts y openpyxl llegaron en fases anteriores).

### Añadido (módulos opcionales — Fase 7 del plan de mejora)

- **Sistema → Módulos** (`GET/PUT /api/modules`, migración 0043): interruptores
  para activar solo lo que se necesita. Análisis y Asistente de IA vienen
  activos; **Panel central viene apagado** (es para quien administra varios
  proxies). Solo el superadmin cambia módulos (queda en Auditoría). Un módulo
  apagado desaparece del menú y sus rutas muestran «Módulo desactivado» con el
  camino para activarlo; no borra datos ni detiene la recolección (los agregados
  de actividad siguen calculándose, para que al encenderlo no falte historia).
- **Panel central** deja de ser un grupo del menú: cuando el módulo está activo,
  aparece como una opción suelta sobre Dashboard. Con el módulo apagado, este
  servidor deja de consultar y de avisar de sus nodos (`node_alert_service`), pero
  puede seguir siendo monitorizado por otro: ese rol (`/api/central/dashboard`)
  no depende del interruptor.
- Instalaciones que ya usaban el Panel central (nodos guardados o monitoreo
  activo) lo conservan encendido tras actualizar: la migración lo detecta.

### Mejorado (análisis con gráficos — Fase 6 del plan de mejora)

- **Panorama rediseñado** (`GET /api/panel/panorama?ventana=24h|7d|30d`, sale de
  los agregados por hora: 20-110 ms): seis indicadores con su variación contra el
  periodo anterior de igual duración (los que suben «mal», como errores o bloqueos,
  se pintan al revés y siempre con flecha y texto), tráfico transferido,
  peticiones permitidas/bloqueadas, reparto de respuestas por tipo (2xx, 3xx,
  bloqueadas por política, 4xx, 5xx), evolución del acierto de caché (con huecos,
  no ceros inventados, en las horas sin tráfico), los cuatro rankings (quién
  consume, qué se visita, qué se bloquea, quién choca con la política), un bloque
  «Requiere tu atención» (cuotas agotadas o por encima del 80% y anomalías
  recientes) y un mapa de calor por día de la semana y hora.
- **Tendencias**: nueva sección «Tendencias del servicio» sobre la consulta puntual
  de usuario o sitio que ya existía: indicadores con comparación, evolución de
  tráfico y peticiones, quién sube/baja/es nuevo entre usuarios y entre sitios,
  frases automáticas (momento de más actividad, día que concentra el tráfico,
  un usuario que genera más del 40% del total) y las horas de más actividad.
- **Actividad de red**: cada pestaña abre con un resumen visual (dona con el
  peso de los tres primeros sobre el total real de la ventana y la evolución del
  tráfico). La ventana por defecto pasa de «últimas 1.000 peticiones» a 24 h (en
  Actividad y en Latencia y errores): con los agregados ya es instantánea.
- **Kit de gráficos común** (`components/charts.tsx`, sobre Recharts, cargado solo
  en las páginas de análisis): una sola definición de colores, ejes y tooltips
  (guía vertical al pasar el ratón), series en orden fijo con paleta validada,
  una sola escala por gráfico (nunca doble eje), estados con texto además de color.
- Grupos: el aviso de la cabecera estaba en español fijo; ahora se traduce.

### Añadido / Mejorado (ancho de banda — Fase 5 del plan de mejora)

- **Reglas de ancho de banda con varios objetivos y selector visual.** «Aplica a»
  deja de ser una lista desplegable larga: cinco iconos (ACLs y categorías,
  Tipo de tráfico, Usuarios, Grupos, Todo el tráfico), cada uno con su buscador
  y casillas, con contador de lo elegido y etiquetas quitables. Una regla puede
  combinar objetos de varios tipos (migración 0042: `targets`, `acl_names`,
  `download_bps`, `shared`). Varios objetivos generan un
  `delay_access N allow <acl>` por objetivo (se combinan con O). Las reglas
  antiguas y los pools que crea `quota_service` siguen funcionando igual y se
  pueden abrir con el editor nuevo cuando su forma lo permite.
- **Tipos de tráfico sin regex**: Vídeo, Audio y música, Descargas grandes y
  Documentos (por extensión, con o sin `?query` al final de la URL).
- **Velocidad en KB/s, MB/s o Mbit/s**, y elección explícita de cómo se reparte:
  compartido entre todo lo elegido (clase 1) o límite por equipo (clase 2).
- Se quita el recuadro negro «Formato Squid generado»: no aportaba nada al admin.
- Las ACLs que crea el mecanismo (`bw_usr_*`, `bw_tipo_*`) no se ofrecen como
  «ACL», y no se pueden borrar mientras una regla las use.
- **Límite de subida y reserva de ancho de banda: no se pueden con Squid**
  (documentado en `bandwidth_service.py` y en el panel). Se probó en vivo con
  Squid 6.14: `client_delay_pools` no reduce la subida (un POST de 3 MB va a
  2,9 MB/s con o sin regla), frena la respuesta hacia el cliente por IP, y su
  `client_delay_access` se evalúa antes de autenticar, así que no distingue
  usuarios. Squid tampoco garantiza ancho a nadie. Ambas cosas se resuelven con
  `tc` en el sistema operativo, fuera de este producto. Medido: una regla por
  usuario (`proxy_auth`) limitada a 300 KB/s descargó a 305 KB/s; una con dos
  objetivos a 250 KB/s, a 250 KB/s.

### Añadido / Mejorado (usuarios, grupos y cuotas — Fase 4 del plan de mejora)

- **Tabla de Usuarios**: cada columna ordena al hacer clic (otro clic invierte;
  «Conexión» pone primero a los conectados), botón «Limpiar filtros» cuando hay
  búsqueda o filtros activos, y el correo se ve bajo el nombre.
- **Correo electrónico opcional** en usuarios locales (migración 0041, en el
  alta y en la edición, validado). Los usuarios LDAP ya lo traían: la
  sincronización lee el atributo `mail` del directorio desde antes.
- **Acciones en bloque** sobre los usuarios seleccionados: habilitar,
  deshabilitar, eliminar y generar credenciales (además de aplicar cuota),
  todas con confirmación (`POST /api/proxy-users/bulk`). El lote escribe el
  htpasswd una vez y reinicia Squid una vez. Las credenciales generadas se
  muestran una sola vez, con copiar y descargar CSV. Los usuarios LDAP solo
  admiten habilitar/deshabilitar (viven en el directorio).
- **Importar / exportar usuarios** (CSV, Excel `.xlsx` o TXT): plantilla
  descargable, encabezados en español/inglés/portugués, «Revisar archivo»
  (simulación que no toca nada) antes de «Importar», informe de filas con
  error por número de fila, modo «omitir existentes» o «actualizar», y
  contraseña generada para quien no la traiga. Un solo bcrypt por usuario en
  paralelo (mil usuarios en segundos, no minutos). Nueva dependencia:
  `openpyxl`. Exportar no incluye contraseñas.
- **Quitar el acceso ya no bloquea la respuesta**: deshabilitar, eliminar o
  resetear la contraseña guardan el cambio y purgan la caché de credenciales
  de Squid (reinicio) DESPUÉS de responder.
- **Cuotas: periodos alineados al calendario.** «Diaria» se restablece a la
  medianoche, «semanal» el lunes y «mensual» el día 1 (hora del servidor;
  revisar `timedatectl`). Antes corrían desde el momento en que se creó la
  cuota (una diaria creada a las 15:00 se restablecía a las 15:00 del día
  siguiente), y un usuario cortado a las 23:00 seguía cortado pasadas las 00:00
  aunque el restablecimiento sí funcionaba. Validado de extremo a extremo:
  tanto «cortar» (el usuario vuelve a estar habilitado) como «limitar
  velocidad» (se retira el pool) se revierten solos al empezar el periodo. La
  tabla de Usuarios muestra «Se restablece <fecha>» (`quota_next_reset`).
- **Grupos como carpetas**: tarjetas compactas en cuadrícula (nombre,
  etiquetas, avatares y nº de miembros) y un detalle en ventana para gestionar
  los miembros. Añadir/quitar es optimista (la pantalla cambia al instante;
  si el servidor falla, se recarga y se avisa).

### Mejorado (interfaz — Fase 3 del plan de mejora)

- **Confirmaciones con el diseño de la plataforma** en lugar del `confirm()`
  del navegador (`components/ConfirmDialog.tsx`, `await confirmar(...)`):
  eliminar ACL, regla, grupo, usuario, categoría, delay pool, administrador,
  nodo, log histórico, cortar conexiones y sincronizar un nodo. Rojo si la
  acción es destructiva (se deduce del texto), foco en «Cancelar», Escape
  cancela, en los tres idiomas.
- **Descargas con feedback real** (`utils/descarga.ts`): Registros e Histórico
  muestran «Preparando la descarga…», el avance en bytes y un error legible;
  antes el botón parecía muerto y una respuesta de error (404/500) se guardaba
  como si fuera el archivo.
- **Auditoría exportable** (`GET /api/audit/export`): CSV (con BOM para Excel)
  o NDJSON, con los filtros de la pantalla más rango de fechas, en streaming.
- **La sincronización diaria de categorías ya no deja «Aplicar cambios»
  pendiente**: si el panel estaba limpio la aplica sola; si el admin tenía
  cambios propios sin aplicar, no los toca.
- «Acciones» de las tablas se alinea de verdad a la derecha (la regla
  `.table-panel thead th` le ganaba por especificidad a `text-right`).
- ACLs: enlace a la documentación junto al ejemplo del campo «Valor» (la
  Documentación abre un artículo con `?articulo=<slug>`), y el nombre de una
  ACL cargada desde archivo se normaliza al escribir, como ya hacía el resto.
- Reglas de acceso: las 4 reglas predefinidas se explican una por una, en
  lenguaje llano, en un bloque plegable.
- Dashboard: «Top usuarios» muestra 6.

### Mejorado (rendimiento, plan de mejora — Fases 1 y 2)

- **Agregados por hora del `access.log` (`rollup_service.py`, migración 0040).**
  Actividad de red, Latencia/errores, Tendencias y el PDF releían y
  parseaban el `access.log` y los rotados (algunos `.gz`) enteros en cada
  petición para ventanas de 24h/7d/30d: 0,6 a 3,4 s por consulta con solo
  3,2 millones de líneas, y cada página hace 5-8 consultas. Un hilo de fondo
  lee ahora solo las líneas nuevas cada 30 s y las suma en tablas `ru_*` por
  hora (con backfill inicial de los rotados, manejo de rotación por inode y
  retención de 120 días, `ROLLUP_RETENTION_DAYS`); las consultas son
  `SELECT ... GROUP BY`: ~7 ms, independiente del tamaño del log (medido:
  3,2 M de líneas ingeridas en 21 s). De paso corrige un fallo silencioso:
  el camino anterior cortaba a 400.000 líneas y devolvía un top de 7 días
  incompleto sin avisar. Resolución = la hora; los percentiles p50/p95 de
  latencia salen de un histograma de cubos fijos. Ventanas de 1h y «últimas
  1000 peticiones» siguen leyendo el log (rápidas y con precisión de minuto).
- **Registros (visor en vivo) ya no escanea 50.000 líneas por consulta.**
  `get_logs` corta apenas tiene la página pedida más una coincidencia (sin
  filtros lee ~50 líneas), con tope de líneas y de tiempo (3 s) y un aviso
  «búsqueda acotada». La paginación usa `has_more` en vez de un total falso.
  Las opciones de los filtros salen de los agregados y se piden una vez, no
  cada 5 s.
- **Añadir/quitar un miembro de grupo responde al instante** (antes varios
  segundos, el doble al quitar). El cambio se confirma en la base de datos y
  la aplicación a Squid corre en segundo plano (serializada, si falla queda
  «pendiente»). Además la ruta de quitar era `async` y reiniciaba Squid en
  línea, congelando el panel entero para todos los admins mientras duraba.
- **Panel Central consulta los nodos en paralelo** con caché de 30 s de los
  fallos: con 5 nodos caídos `/central/dashboard` tardaba 16 s (suma de
  timeouts); ahora, lo que tarde el más lento, y un nodo recién caído no
  vuelve a esperar sus timeouts en cada refresco.
- **LDAP: listar grupos falla rápido** (timeouts 4 s/8 s en vez de 10 s/15 s)
  cuando el directorio no responde; la página de Grupos lo pedía en cada
  visita.

### Corregido

- **Un simple hipo del daemon Docker durante `reconfigure` podía disparar
  una recreación completa del contenedor (corte real de servicio), sin que
  el puerto hubiera cambiado.** `verify_published_port`/`verify_port`
  devolvían `False` tanto ante un desajuste de puerto confirmado como ante
  un fallo de la propia comprobación (daemon inalcanzable, error
  transitorio de la API de Docker), y `_apply_squid_config` trataba ambos
  casos como «cambió el puerto», llamando a `restart_squid()`. Reproducido
  en vivo: al cargar una ACL de archivo grande (millones de dominios), el
  `reconfigure` que la carga puede tardar decenas de segundos con el
  daemon ocupado, y el siguiente «Aplicar cambios» (p. ej. al agregar otra
  ACL) caía justo en esa ventana. Ahora `verify_port` devuelve `None`
  cuando la comprobación en sí no se pudo completar, y solo un `False`
  explícito (desajuste confirmado) dispara el restart; un `None` queda
  como advertencia en el log y sigue con el `reconfigure` normal.
- **La actualización desde el panel podía fallar para siempre con `fatal:
  $HOME not set`, sin forma de autorepararse.** `upgrade-nativo.sh`,
  `upgrade-docker.sh` e `install.sh` declaraban el repositorio como
  confiable ante git con `git config --global --add safe.directory`, que
  necesita `$HOME` para ubicar `~/.gitconfig`; una unidad transient de
  `systemd-run` no fija `HOME` por sí sola. El fix anterior (0.24.8, commit
  `7e70e68`) le agregó `--setenv=HOME=/root` a la invocación de
  `systemd-run` en `autoupdate-check.sh`, pero ese archivo solo se
  actualiza cuando una actualización se aplica *con éxito* —exactamente lo
  que este bug impedía—, dejando a cualquier instalación anterior a 0.24.8
  sin forma de salir del bucle solo con reintentar desde el panel. Ahora
  los tres scripts usan `--system` en vez de `--global` (igual que
  `install-nativo.sh`, que ya lo hacía así) para no depender de `$HOME` en
  absoluto en esa operación, y además fijan `HOME=/root` al arrancar,
  defensivamente, para no depender de que quien los invoque (hoy o en el
  futuro) se acuerde de pasarlo. **Nota para instalaciones anteriores a
  0.24.8 ya atascadas en este error**: el fix vive en los mismos scripts
  que el `git fetch` roto no llega a traer, así que no se autorepara solo
  reintentando desde el panel — requiere una intervención única (por SSH)
  para destrabar esa instalación puntual antes de que pueda volver a
  actualizarse sola. Afecta a instalaciones entre 0.24.2 y 0.24.7; pasos
  detallados y el comando exacto en
  [docs/actualizacion.md](docs/actualizacion.md#la-actualización-desde-el-panel-falla-con-fatal-home-not-set).
- **El panel dejaba de cargar para todos los administradores bajo uso
  concurrente.** `get_current_admin` (`backend/app/services/auth_service.py`)
  estaba declarada `async def` pero hacía una consulta SQLAlchemy síncrona
  por dentro; al ejecutarse en el único event loop de uvicorn — en vez de en
  el threadpool que Starlette reserva para dependencias `def` normales — esa
  consulta bloqueaba el backend entero para todos los usuarios mientras
  corría, agotando el pool de conexiones a la base de datos. Ahora es una
  función `def` normal.
- **22 mensajes de error del backend no tenían traducción a inglés ni
  portugués** (`backend/app/i18n.py`) y salían en español sin importar el
  idioma elegido en el panel. Concentrados en monitoreo centralizado
  (`routes/central.py`), cuotas por grupo (`routes/group_quotas.py`,
  `routes/quotas.py`), categorías de bloqueo (`routes/acls.py`) y grupos LDAP
  (`routes/user_groups.py`). Traducciones agregadas.

### Agregado

- **Columna "Conexión" en la tabla de Usuarios**, con un filtro "Solo
  conectados ahora", para ver de un vistazo quién está en línea.
- **Endpoint liviano `GET /api/panel/usuarios-conectados`**
  (`backend/app/routes/metrics.py`) para no depender del `/dashboard`
  completo solo para saber quién está conectado — corrige el enlace "ver
  todos" de la tarjeta "Usuarios conectados ahora", que bajo carga podía
  tardar más de 10 segundos y devolver una lista vacía.
- Rediseño de la tarjeta "Usuarios conectados ahora" del Dashboard en las
  resoluciones Estándar y Amplia: badge de nombre en el borde de la
  tarjeta, ocupación de cuentas habilitadas, barra de progreso por usuario y
  panel resumen en la vista Amplia.

---

## [0.24.9] - 2026-09-14

Correcciones de la auditoría integral del 2026-09-14
(`docs/audits/2026-09-14-audit-full.md`), motivada por dos comportamientos
reportados en vivo: «hago la actualización desde el panel, pero sigue la
misma versión y sigue avisando que hay una actualización», y «después de
un upgrade el admin no acepta la contraseña». El primero es un bug real
(abajo). El segundo se investigó con el `audit_log` y el journal de una VM
de pruebas y **no es un bug del backend**: nada en el código cambia la
contraseña del admin por sí solo, y el hash guardado correspondía a lo que
el formulario de cambio obligatorio recibió del navegador —lo más probable
es que el gestor de contraseñas del navegador haya sugerido/guardado una
contraseña distinta de la que se creía haber escrito—. `reset-admin-password.sh`
sigue siendo la salida en ese caso.

### Corregido

- **Una actualización que fallaba a mitad se reportaba en el panel como
  «aplicada».** `autoupdate-check.sh` leía el código de salida con
  `systemctl show <unidad> -p ExecMainStatus`, pero la unidad se lanza con
  `systemd-run --collect`, que la descarga apenas termina; sobre una unidad
  ya descargada `systemctl show` responde un stub con `Result=success` y
  `ExecMainStatus=0` sin importar cómo salió —verificado en Ubuntu 24.04 /
  systemd 255 con una unidad que salía con código 3—. Es también la razón
  por la que el bug de 0.24.8 (el actualizador matándose solo) pasó tanto
  tiempo inadvertido: cada intento quedaba registrado como éxito. Ahora el
  resultado lo escribe quien lo conoce: `upgrade-nativo.sh` deja
  `backend/.update_result` («ok»/«error» + commit) con un `trap` de EXIT que
  cubre también los cortes inesperados, y `autoupdate-check.sh` lee y
  consume ese archivo; sin archivo, se registra error —nunca éxito por
  ausencia de evidencia—. (Auditoría 2026-09-14, hallazgo 10-001.)
  **Nota para instalaciones anteriores a 0.24.8**: el fix vive en el propio
  actualizador, así que una instalación en la que «Actualizar ahora» nunca
  llegó a correr nada necesita **una** actualización manual
  (`sudo bash upgrade-nativo.sh`); a partir de ahí el botón del panel
  funciona y, si falla, lo dice.
- **En despliegue Docker, `DATA_KEY` nunca llegaba al backend.** `install.sh`
  la generaba y la escribía en el `.env` desde que existe, pero
  `docker-compose.yml` no la listaba en `environment` del servicio
  `backend` —compose solo inyecta lo que se lista ahí—, así que el backend
  arrancaba con `DATA_KEY=""` y guardaba las credenciales de terceros
  (LDAP, SMTP, Telegram, IA, proxy padre, keytab) en texto plano sin
  avisar. Agregada la línea, más un test que cruza `.env.example` contra el
  compose para que no vuelva a faltar ninguna. Tras actualizar, volver a
  guardar cada credencial desde el panel para que quede cifrada (la lectura
  de valores viejos en claro sigue funcionando). (Hallazgo 05-005.)
- **El frontend tenía un error de TypeScript que nadie veía**: `vite build`
  transpila sin comprobar tipos, y el CI solo corría el build. Corregido el
  error (`ACLs.tsx`, `value` puede ser `null` en una ACL de archivo) y
  añadido `npm run typecheck` al `package.json` y al CI antes del build.
  (Hallazgo 13-001.)
- **El nginx de la instalación nativa no enviaba `Content-Security-Policy`
  ni comprimía**, a diferencia del de Docker: el mismo panel quedaba con
  distinta postura de seguridad según cómo se instalara. Copiadas la CSP y
  la configuración de gzip de `frontend/nginx.conf`, con un test que exige
  que sean idénticas. (Hallazgo 11-002.)
- **`upgrade-nativo.sh` hacía el backup dos veces** por el relanzamiento tras
  el `git reset` introducido en 0.24.7; la segunda pasada ahora lo salta.
- El mensaje de «archivo demasiado grande» (413) al cargar dominios estaba
  fijo en español; pasa por i18n como todo lo demás. (Hallazgo 14-001.)
- Comentarios de scripts con IPs públicas de servidores reales
  reemplazados por descripciones neutras. (Hallazgo 08-001.)
- `install-nativo.sh`: `git config --system --add safe.directory` sumaba
  una línea idéntica a `/etc/gitconfig` en cada upgrade; ahora comprueba
  antes. Comentarios del temporizador que decían «cada 5 min» (es cada
  minuto) y una referencia a `docs/actualizaciones.md` (el archivo es
  `docs/actualizaciones-automaticas.md`).

## [0.24.8] - 2026-09-14

### Corregido

- **La actualización automática desde el panel («Actualizar ahora», o el
  temporizador de cada 5 min) se mataba sola a los pocos segundos de
  arrancar, sin ningún rastro visible del error.** `upgrade-nativo.sh` se
  relanzaba con `setsid` para sobrevivir a un corte de SSH —pensado para
  cuando un admin lo corre a mano—, pero `autoupdate-check.sh` ya lo invoca
  con `systemd-run --collect`, que de por sí desliga el proceso de cualquier
  sesión SSH. `setsid` separaba la sesión pero no sacaba al proceso del
  cgroup de esa unidad: en cuanto el primer proceso salía con `exit 0` (tras
  relanzarse en segundo plano), systemd daba la unidad por terminada y
  mataba TODO el cgroup —incluido el hijo recién desprendido, casi siempre
  antes de que escribiera una sola línea de log—, mientras el propio
  `autoupdate-check.sh` registraba `apply.status: "ok"` sin que la
  actualización real hubiera corrido ni un segundo. Al arreglarlo apareció
  un segundo bug, tapado hasta entonces por el primero: la unidad de
  `systemd-run` tampoco fijaba `$HOME`, y `git` lo necesita (`fatal: $HOME
  not set` al primer `git config --global`). Verificado en vivo de punta a
  punta sobre 192.0.2.135, incluido el flujo real de «Actualizar
  ahora».
- **`apply.status` podía quedar pegado en `"running"` para siempre**, con el
  panel avisando «actualización en curso» mucho después de que en realidad
  ya había terminado. Con `set -o pipefail` activo, si `journalctl` no
  devolvía ninguna línea útil para el log que se muestra en el panel (por
  ejemplo si solo había la línea de ruido que ya se descarta), `grep -v`
  salía con código 1 y eso mataba todo `autoupdate-check.sh` antes de
  llegar a `escribir_apply "ok"` —mismo tipo de trampa de `pipefail` que el
  propio script ya evita en otro punto (`leer_campo`), pero a la que este
  `grep` se le había quedado afuera. Visto en vivo actualizando
  192.0.2.135 a esta misma versión.
- **La sección «hay una actualización disponible» seguía ahí después de
  aplicar una actualización con éxito**, y el aviso de «recargá la página»
  tampoco aparecía. `autoupdate-check.sh` solo actualizaba la sección
  `apply` del estado al terminar; la sección `check` (de la que depende ese
  aviso) quedaba con los valores de *antes* de actualizar hasta el próximo
  chequeo manual o el del hilo de 6 h. Ahora se refresca sola al confirmar
  que la actualización terminó bien.
- **El toast de «Aplicar cambios» se autodescartaba a los 6 s incluso en
  error**, sin dejar tiempo a leerlo ni copiarlo —el componente de toast
  compartido ya tenía esta corrección (los errores se quedan hasta que se
  cierran a propósito), pero el botón de la barra superior usa su propia
  implementación aparte, que nunca la había heredado.
- **`ADMIN_INITIAL_PASSWORD` no se preservaba entre actualizaciones.**
  `install-nativo.sh` ya preservaba `SECRET_KEY`, `DATA_KEY` y otras
  variables del `.env` previo al reinstalar, pero esta no estaba en la
  lista: cada actualización generaba una contraseña aleatoria nueva y la
  escribía en `.env` aunque nunca se aplicara de verdad (el admin ya
  existía desde la primera instalación). Quien miraba `.env` después de
  actualizar veía una contraseña que parecía «la actual» pero nunca lo fue.
- **Un error 413 (archivo demasiado grande) al cargar dominios en ACLs
  mostraba el mensaje genérico e inútil «Error: Error 413».** nginx corta
  la petición antes de que llegue al backend y responde con su página de
  error HTML de siempre, no JSON —el cliente intentaba parsearlo como JSON
  del backend y caía al mensaje genérico. Ahora indica el límite real (250
  MB).

### Agregado

- **`reset-admin-password.sh`**, al estilo `pihole -a -p`: resetea la
  contraseña de un administrador sin necesitar la actual, corriendo
  directo en el servidor (`sudo` en nativo, `docker exec` en Docker).
  Reactiva la cuenta, fuerza a cambiarla en el próximo login e invalida
  cualquier sesión JWT ya emitida. Documentado en
  [docs/production.md](docs/production.md#recuperar-el-acceso-si-se-pierde-la-contraseña)
  y [docs/instalacion-nativa.md](docs/instalacion-nativa.md), y agregado
  como `make reset-password`.

## [0.24.7] - 2026-09-10

### Corregido

- **Una instalación que ya había quedado «pegada» por el fallo de 0.24.5 no se
  recuperaba sola al actualizar a 0.24.6.** Aquel fallo (`project_dir()` bajo
  `/root`) escribía el `squid.conf` definitivo en disco y moría **antes** del
  `squid -k reconfigure`. Al rearrancar, el backend veía el marcador de
  «configuración generada» en el fichero y concluía que no había nada que
  hacer —pero Squid seguía con la provisional en memoria (solo `localhost`,
  `403` sin credenciales)—. Verificado en vivo actualizando una VM de pruebas a
  0.24.6: los contenedores quedaban sanos y en 0.24.6, pero el proxy seguía en
  `403`. Ahora, cuando el `squid.conf` en disco ya es el definitivo, el
  arranque **fuerza igualmente un `reconfigure`** (idempotente y barato) para
  garantizar que el proceso corre lo que hay en disco. Con esto, actualizar a
  esta versión desatasca esas instalaciones sin ningún paso manual.

## [0.24.6] - 2026-09-10

### Corregido

- **Instalación Docker bajo `/root`: el panel arrancaba pero no configuraba
  Squid.** Si el proyecto se clona dentro de `/root` (o cualquier ruta sin
  permiso de traversía para «otros»), el usuario sin privilegios con el que
  corre el backend en su contenedor (uid 999) no puede leer
  `docker-compose.yml` a través del bind-mount. `project_dir()` propagaba el
  `PermissionError` y tumbaba `apply_squid_config` entero: el proxy se quedaba
  en el arranque provisional —solo `localhost`, responde `403` sin
  credenciales en vez del `407` esperado— sin ningún error claro; en el log
  del backend solo quedaba un `INFO`. Detectado probando una instalación desde
  cero en `main` (una VM de pruebas, 2026-09-10). Ahora:
  - `project_dir()` degrada a «no disponible» (con un `WARNING` explicativo) en
    vez de lanzar. El `squid -k reconfigure` por el SDK de Docker no necesita
    esa ruta, así que la configuración **sí se aplica** y el proxy pasa a
    exigir autenticación (`407`). Lo único que no funciona con la ruta
    inaccesible es sincronizar el `.env` al **cambiar el puerto** desde el
    panel, y eso ya avisa por separado.
  - `install.sh` comprueba **antes de levantar nada** que la ruta de
    instalación es accesible para ese usuario y, si no lo es, se detiene con
    instrucciones (mover a `/opt/squid-manager`, o `chmod o+x` del directorio
    que lo impide).
- **`install.sh` no declaraba el proyecto como `safe.directory` de git.** Tras
  instalar, un `git` manual en el directorio fallaba con `detected dubious
  ownership` (el entrypoint del backend hace `chown` a uid 999 y el admin
  corre git como root). Ahora se declara en la instalación, idempotente, igual
  que ya hacían los `upgrade-*.sh`.

### Documentación

- `docs/installation.md`: aviso de no clonar en `/root`, y lista del **ruido
  esperado durante la build** (el `mv /etc/resolv.conf … Device or resource
  busy`, los helpers de Squid `found but cannot be built`, `Translation is
  disabled`, `pip as root`) para no confundirlo con errores.

## [0.24.5] - 2026-09-10

### Corregido

- **`upgrade-docker.sh` y `upgrade-nativo.sh` no sobrevivían a un corte de
  SSH.** Corridos como `ssh host "bash upgrade-docker.sh"`, un corte de la
  conexión durante el build de Squid (10+ min) manda `SIGHUP` y mata el
  script a mitad: el `git reset` ya aplicado pero los contenedores sin
  recrear (o `install-nativo.sh` a medio correr), el código en disco por
  delante de lo que corre y sin una señal clara de qué pasó. Incidente real
  en un servidor de producción (Docker: build hecho, contenedores viejos
  todavía sirviendo) y reproducido en una VM de prueba (`Remote side
  unexpectedly closed network connection`). Ahora, **antes** del backup y del
  `git reset`, el script se re-lanza desligado de la terminal (`setsid`, con
  toda la salida a `upgrade-<modo>-<fecha>.log`) y la invocación original sale
  enseguida indicando el log y cómo seguirlo con `tail -f`. Guardas:
  `SQUIDMGR_UPGRADE_DETACHED` (evita el re-lanzamiento infinito) y
  `SQUIDMGR_UPGRADE_FOREGROUND=1` como opt-out para `tmux`/`screen` o consola
  local. Si falta `setsid`, se corre en primer plano como antes.
- **El log de un upgrade desligado no decía si había terminado bien.** Los dos
  scripts terminan ahora con una línea inequívoca —`ACTUALIZACION COMPLETADA`
  o `LA ACTUALIZACION NO TERMINO BIEN`— y salen con código distinto de 0 si la
  verificación final falla.
- **`upgrade-docker.sh` verificaba `/health` contra `localhost:$WEB_PORT` del
  host.** Ese puerto puede estar detrás de un proxy inverso (aaPanel, nginx) o
  incluso ocupado por otro servicio —visto en un servidor real donde `:3000`
  era Grafana—, y además `/health` redirige a `/login` para peticiones que no
  vienen de localhost desde la 0.24.x. Ahora la comprobación se hace **desde
  dentro del contenedor `backend`**, donde la respuesta es el JSON con la
  versión.

## [0.24.4] - 2026-09-10

### Corregido

- **`upgrade-docker.sh` y `upgrade-nativo.sh` no comprobaban que estuvieran
  corriendo en el modo correcto.** El path `/opt/squid-manager` es el default
  de los dos modos de despliegue, y los dos scripts se recomiendan en la doc,
  así que correr el que no toca es un error fácil. `upgrade-docker.sh` en una
  instalación nativa hacía el backup y el `git reset --hard` —mutando el
  checkout— y recién moría en el paso 3 con `docker: command not found`, un
  error que no explica nada. Encontrado en un despliegue real. Ahora los dos
  scripts comprueban, **antes de tocar nada**:
  - `upgrade-docker.sh`: aborta si el `.env` dice `DEPLOY_MODE=native`, si no
    hay comando `docker`, o si falta el plugin `docker compose` v2 —apuntando
    a `upgrade-nativo.sh`—.
  - `upgrade-nativo.sh`: aborta si el `.env` dice `DEPLOY_MODE=docker`, si hay
    contenedores `squidmgr-*` corriendo, o si no hay `systemctl` —apuntando a
    `upgrade-docker.sh`—.

  Verificado en vivo (una VM de pruebas): los cuatro casos abortan con un mensaje
  claro y **sin haber creado ningún backup ni tocado el checkout**.

## [0.24.3] - 2026-09-10

### Corregido — documentación

- **`docs/proxy-padre.md` contradecía lo que el producto hace desde la 0.22.0.**
  Decía «Squid solo sabe presentar autenticación básica a un padre» y «Squid no
  puede autenticarse contra un padre con NTLM ni Kerberos», cuando el método
  `passthru` (RFC: reenvía las credenciales del usuario final) llega justo a un
  padre que exige Digest/NTLM/Negotiate. Reescritas las secciones «Las cuatro
  piezas → 1», «Configuración paso a paso → En el hijo» y «Limitaciones» para
  cubrir `fixed` vs `passthru` y la restricción de `passthru` (incompatible con
  que el hijo autentique a sus propios clientes). Es la guía que se lee para
  ese escenario, y la que indexa el asistente de IA.
- **`backend/app/services/parent_proxy_service.py`**: el docstring y el mensaje
  del botón «Probar conexión» ante un padre con NTLM/Digest decían «no se
  resuelve aquí» sin mencionar `passthru`. Ahora apuntan al método correcto.
- **`docs/actualizacion.md`**: el camino manual de actualización en Docker
  (`git pull`) pegaba contra el mismo `detected dubious ownership` que se
  corrigió en `upgrade-docker.sh` —el `entrypoint.sh` del backend le cambia el
  dueño al directorio del proyecto—; agregado el `git config --global --add
  safe.directory` y el `REINDEX DATABASE` que el script hace solo. Y una nota
  sobre volver a una versión anterior a la 0.22.0 en nativo: `alembic` falla al
  importar si se recreó el `.venv` sin `pgvector`.
- **README (3 idiomas)**: el requisito de «2 núcleos» se presentaba como piso,
  sin haberse probado con 1. Reformulado como recomendación, aclarando que con
  1 núcleo las builds son más lentas pero no hay límite duro comprobado.

## [0.24.2] - 2026-09-10

### Corregido

- **`upgrade-docker.sh` y `upgrade-nativo.sh` abortaban con `detected dubious
  ownership`** en el paso 2 (git). git 2.35.2+ se niega a operar sobre un repo
  cuyo dueño no es quien corre git, y en Docker eso es lo normal, no la
  excepción: `entrypoint.sh` del backend hace `chown` del directorio del
  proyecto al usuario sin privilegios (uid 999) en cada arranque, y el script se
  corre como root. Los dos scripts ahora declaran el directorio como
  `safe.directory` de git antes del primer comando git, de forma idempotente
  (solo lo agregan si no estaba). Encontrado en un despliegue real
  (`/www/dk_project/dk_app/squid-manager`).

## [0.24.1] - 2026-09-10

Correcciones al camino de actualización, encontradas probando en vivo el upgrade
de una instalación 0.21.0 real a `main` (una VM de pruebas), en Docker y en nativo.

### Corregido

- **Los índices de texto quedaban lógicamente corruptos al actualizar en Docker.**
  Hasta la 0.21.0 la imagen de Postgres era `postgres:16-alpine` (musl), que
  inicializa la base con `en_US.utf8` **sin registrar versión de *collation***.
  Desde la 0.22.0 la imagen es `pgvector/pgvector:pg16` (glibc). Al cambiar de
  imagen, Postgres **no emite ningún warning** —no hay versión previa que
  comparar— pero el orden con el que compara texto sí cambia: los índices B-tree
  de columnas de texto (entre ellos el `UNIQUE` de `proxy_users.username`)
  quedaban ordenados con el criterio viejo. Confirmado con `amcheck`:
  `item order invariant violated`. Consecuencia: un `SELECT ... WHERE username =
  X` por índice podía no encontrar la fila, y el `UNIQUE` podía dejar pasar un
  duplicado. `upgrade-docker.sh` ahora corre `REINDEX DATABASE` después de
  levantar los contenedores (rápido, idempotente, no-fatal si falla).
- **`docker-compose.yml` inicializa la base con `--locale=C.UTF-8`**: orden de
  texto por byte (como `--lc-collate=C` que ya usa `install-nativo.sh` en modo
  nativo) con ctype UTF-8, y **sin versión de *collation***. Una instalación
  nueva creada así es inmune a cualquier cambio futuro de imagen de Postgres o
  de libc. Solo afecta a un volumen que se inicializa de cero; los existentes
  los cubre el `REINDEX` de arriba.
- **`upgrade-nativo.sh` asumía `/opt/squid-manager`.** No todas las
  instalaciones están ahí. Ahora deriva `INSTALL_DIR` del directorio donde vive
  el propio script (igual que `upgrade-docker.sh` con `PROJECT_DIR`), salvo
  override explícito por variable de entorno. Verificado corriéndolo desde una
  ruta no estándar, por ruta absoluta y con override.
- **`docs/actualizacion.md`**: el camino manual de actualización nativa no
  advertía que la extensión `pgvector` hay que crearla como superusuario
  **antes** del `systemctl restart` —si no, la migración 0014 deja el backend en
  bucle de reinicio con `permission denied to create extension "vector"`—.
  Agregado como paso obligatorio, con el comando exacto y la receta de
  recuperación. Y el comando recomendado apuntaba a `BRANCH=pruebas` en vez de
  `BRANCH=main`.

## [0.24.0] - 2026-09-09

Remediación de la auditoría completa del 2026-09-09 (`docs/audits/` no se versiona,
ver la conversación de esa fecha para el detalle completo de cada hallazgo).

> ⚠️ **Rompe compatibilidad de sesión al desplegar**: la migración de `python-jose`
> a `PyJWT` (ver más abajo) invalida todas las sesiones activas de cualquier
> despliegue en el momento en que se aplique — cada admin conectado tiene que
> volver a iniciar sesión. No afecta datos ni configuración, solo sesiones.
> Avisar antes de desplegar en producción.

### Agregado

- **Auditoría de `squid_config`, `parent_proxy`, `notifications`, `kerberos`, `ai` y
  `update`**: estos seis módulos no escribían ninguna entrada en `audit_log` pese a
  que el README promete «log de todos los cambios». Nunca se registra el valor de
  un secreto, solo si cambió o no.
- **Cifrado en reposo de las 7 credenciales de terceros** (`bind_password` de LDAP,
  `smtp_password`, `telegram_bot_token`, las API keys del asistente de IA, la
  contraseña del proxy padre, el keytab de Kerberos): antes vivían en texto plano
  en la base. Nueva `DATA_KEY` en el `.env` (deliberadamente separada de
  `SECRET_KEY`), generada automáticamente por los dos instaladores y nunca
  regenerada sola. Migración de doble lectura: una instalación existente sin
  `DATA_KEY` configurada sigue funcionando en texto plano hasta que se configure y
  cada campo se vuelva a guardar.
- **Paginación** en `/api/proxy-users/`, `/api/acls/` y `/api/ldap/users`
  (`limit`/`offset`, con un `limit` por defecto generoso para no romper a quien ya
  consume la API sin estos parámetros).

### Corregido

- **El workflow de CI nunca ejecutó un solo test** desde que existe (42 corridas,
  42 fallidas): invocaba `pytest tests/` en vez de `python -m pytest tests/`.
- **`.gitignore` no cubría los volcados de `backup-database.sh`**: un `git add -A`
  en un servidor con backups acumulados los hubiera subido al repo, con hashes
  bcrypt, contraseñas de servicio y API keys en texto plano.
- **`install.sh` (Docker) dejaba el `.env` con permisos por defecto**: ahora
  `chmod 600`, igual que ya hacía `install-nativo.sh`.
- **Instalación nativa en Debian 12** (ver el detalle en la conversación del
  2026-09-09): pgvector no está en los repos propios de Debian y el instalador
  nunca agregaba el repositorio oficial de PostgreSQL; un Debian 12 mínimo no trae
  `sudo` de fábrica; sin pinear la prioridad del repo PGDG, una actualización
  posterior reemplazaba Postgres 15 por 18 sin avisar.
- **Migración de `python-jose` a `PyJWT`**: `python-jose` exige `pyasn1<0.5.0` en
  su propio metadata de PyPI, lo que dejaba 16 avisos de seguridad de
  `pyasn1`/`ecdsa` sin poder cerrarse por más que se intentara fijar `pyasn1` a una
  versión más nueva. `PyJWT` no depende de ninguno de los dos para HS256 (el único
  algoritmo que usa este proyecto), así que `pyasn1` ya se pudo subir a `0.6.4`
  también.
- **`request.url.path` en el rate limit de login** cambiado a `request.scope["path"]`,
  fuera de la superficie de los avisos de reconstrucción de URL de `starlette`.
- **N+1 al listar/exportar grupos de usuarios**: una sola consulta agrupada en
  memoria en vez de una por grupo.
- **Estado del buffer de red en `/tmp`**: movido a `BACKEND_DIR/.network_state.json`
  — en el despliegue nativo `/tmp` es compartido con el resto del sistema.
- **Imagen LXC publicada con claves reales**: no se pudo regenerar (2.99 GB, en un
  servidor propio sin acceso desde aquí), pero `backups/README.md` ahora pone la
  rotación de `SECRET_KEY`/`DB_PASS` como el primer paso obligatorio, con un aviso
  prominente al principio del documento.
- Documentación: endpoint `POST /api/squid/dns/test` (no estaba documentado),
  versión de `psycopg` desactualizada en el mensaje de error citado en los 3
  README, `CONTRIBUTING.md` sin mencionar cómo correr los tests, checklist de
  etiquetado de versión agregado a `docs/actualizacion.md`.
- Accesibilidad: 17 de 87 etiquetas de formulario sin asociar a su campo,
  empezando por las páginas de configuración sensible (LDAP, proxy padre,
  ajustes de Squid) — el resto queda para una próxima tanda.
- `docker-compose.yml`: `mem_limit` en `backend` (512m) y `squid` (1g); imágenes
  base fijadas (`node:20.18-slim`, `nginx:1.27-alpine`,
  `docker-socket-proxy:0.3`) y `npm ci` en vez de `npm install`; el volumen
  completo del proyecto montado en el backend queda registrado como riesgo
  aceptado, con su porqué.
- Cuatro etiquetas de git que faltaban: `v0.22.0`, `v0.23.0`, `v0.23.1`, `v0.23.2`.

## [0.23.2] - 2026-09-09

### Corregido

- **Instalación nativa en Debian 12: `[ERROR] No se pudo instalar postgresql-15-pgvector`**. Reportado
  por un usuario en producción. Causa confirmada contra las fuentes oficiales de cada distro y
  reproducida en un Debian 12 limpio: pgvector recién entró al archivo propio de Debian a partir de
  trixie (Debian 13); en bookworm no existe bajo ningún nombre en los repos por defecto — el
  instalador nunca agregaba el repositorio oficial de PostgreSQL (PGDG), que es donde vive ese
  paquete en Debian 12. En Ubuntu nunca se notó porque `universe` ya lo trae. `install-nativo.sh`
  ahora agrega el repo PGDG solo en Debian, solo para ese paquete.
- **Instalación nativa en Debian 12: `sudo: command not found`**, encontrado validando el fix
  anterior. Un Debian 12 mínimo/netinstall no trae `sudo` de fábrica (a diferencia de Ubuntu Server);
  el propio script lo usa desde el principio (crear la base como el usuario `postgres`) y en tiempo
  de ejecución el backend depende de él. Se agregó a la lista de paquetes requeridos.
- **Instalación nativa en Debian 12: una actualización posterior reemplazaba Postgres 15 por 18 sin
  avisar**, encontrado validando la idempotencia del fix del pgvector. Sin pinear la prioridad del
  repositorio PGDG, este le "gana" al propio de Debian en cualquier instalación futura del
  metapaquete `postgresql` a secas — exactamente lo que hace este mismo script en cada re-corrida.
  Se agregó un pineo específico (`Pin-Priority: -1` solo para el metapaquete `postgresql`, no para
  todo el repositorio) que bloquea el salto de versión mayor sin afectar la instalación de
  `postgresql-15-pgvector` en sí.

  Los tres validados de punta a punta en un Debian 12 real: instalación desde cero, dos
  actualizaciones (re-corridas) sucesivas y 397/397 tests, sin ningún salto de versión de Postgres
  ni pérdida de datos.

## [0.23.1] - 2026-09-09

### Corregido

- **Reindexación de la documentación del Asistente de IA**: se perdía todo el progreso si el
  corpus tardaba más que el `proxy_read_timeout` de nginx (120s) en indexarse por completo, porque
  todo se guardaba en una única transacción al final. Ahora cada archivo se confirma en la base por
  separado, y el timeout de nginx sube a 300s. También se agregó un candado para que dos
  reindexaciones simultáneas (dos pestañas, dos administradores) no se pisen entre sí.
- **Pregunta en vivo del Asistente de IA sin aviso claro cuando el proveedor falla**: si el
  proveedor devolvía un error transitorio (429 por límite de cuota agotado, 503 por alta demanda),
  el sistema reintentaba hasta 3 veces con esperas de hasta 60s cada una —hasta 3 minutos de espera
  silenciosa antes de mostrar cualquier mensaje—. La reindexación de fondo mantiene esos reintentos
  (tiene sentido insistir sin nadie mirando la pantalla), pero una pregunta en vivo ahora reintenta
  una sola vez y avisa enseguida, con un mensaje que indica el motivo real (cuota agotada o
  proveedor saturado) en vez del texto crudo del proveedor.

## [0.23.0] - 2026-09-09

### Agregado

- **Actualizaciones desde el propio panel** (instalación nativa): comprueba contra la API pública de
  GitHub si hay una versión nueva, muestra los commits de diferencia, y permite aprobarla —de
  inmediato o programada para una fecha y hora— sin entrar por SSH. El panel web **nunca** ejecuta la
  actualización en sí ni gana ningún permiso nuevo: solo puede aprobarla (escribir un archivo de
  estado, mismo nivel de privilegio que guardar cualquier otro ajuste). Un temporizador de systemd que
  ya corría como root, con exactamente una línea nueva y fija de `sudoers` (sin argumentos variables),
  es quien decide si corresponde actuar y aplica el mismo `upgrade-nativo.sh` que ya se usaba a mano,
  en una unidad aparte para sobrevivir al propio reinicio del panel. Revisa cada minuto; aprobar
  "ahora" adelanta ese chequeo en vez de esperar. Avisa con un botón de recargar, en cualquier página,
  en cuanto el commit servido cambia. Ver `docs/actualizaciones-automaticas.md`.

### Corregido

- El botón "Aplicar ahora" del aviso del Dashboard no mostraba el motivo cuando Squid rechazaba la
  configuración (DNS que no responde, etc.) — reintentaba en silencio en vez de explicar por qué,
  a diferencia del botón de la barra lateral, que sí lo hacía.

## [0.22.0] - 2026-09-08

### Agregado

- **Asistente de IA**: responde preguntas en lenguaje natural sobre el uso del panel citando de qué
  archivo y sección de la documentación salió cada respuesta. Solo lee `README.md` + `docs/*.md` en
  español —nunca la base de datos, el `squid.conf` real ni credenciales—; búsqueda híbrida (embeddings
  + texto completo de Postgres, con `pgvector`), apagado por defecto. Ver `docs/asistente-ia.md`.
- **Backup y restore automatizados de la base de datos**, con retención configurable, listos para cron
  en los dos modos de despliegue (`backup-database.sh` / `restore-database.sh`).
- **Autenticación Digest (RFC 2617)**, como proxy padre e hijo: el navegador nunca envía la
  contraseña en claro, solo un hash. Helper propio (`squid/digest_auth_helper.py`), solo usuarios
  locales — sin soporte de LDAP, porque exigiría que el directorio guarde el HA1 en un atributo no
  estándar.
- **Histórico de logs organizado por año/mes** (`archive/historical/AAAA/MM/`), con un `index.json`
  precalculado por mes (`build_monthly_index.py`) para que el módulo de histórico del panel no tenga
  que releer el `.gz` entero en cada consulta. Script de migración
  (`squid/migrate-old-monthly-logs.sh`) para instalaciones que ya venían con el layout plano anterior.
- **`proxy_auth_scheme='none'`**: un Squid hijo puede dejar de pedir usuario/contraseña propios cuando
  el control de acceso real lo hace el proxy padre. Bloqueado si no hay un padre habilitado o si
  existen grupos de usuarios (que dependen de la autenticación local).
- **Importador de `squid.conf` ajenos reescrito**: soporta `include` (resuelto por nombre de archivo),
  clasifica cada directiva en importable / reconocida-pero-no-soportada / desconocida, y separa el
  análisis (nada se escribe) de la aplicación explícita.
- **Carga masiva de dominios para ACLs** (blocklists grandes): por debajo de 200 dominios la ACL sigue
  siendo inline; por encima, se respalda en un archivo aparte que Squid lee directo, en vez de una
  única línea de squid.conf con miles de entradas.

### Corregido — seguridad

- **El backend ya no monta `/var/run/docker.sock` directo** ni corre como root: habla con Docker a
  través de `docker-socket-proxy` (bloquea build/swarm/secrets/plugins/nodos/servicios/sesión/auth), y
  el proceso corre como usuario sin privilegios (`squidmgr`). Ver el riesgo actualizado en
  `docs/project-log.md`.
- **El límite de intentos de login por cuenta se aplicaba antes de validar la contraseña**: cualquiera
  podía dejar sin acceso al admin real mandando unas pocas contraseñas mal escritas contra su usuario.
  Ahora la contraseña se valida siempre primero; el límite solo frena intentos que ya son incorrectos.

### Dependencias — actualizadas (cierre de los hallazgos 06-001/06-002 de la auditoría 2026-09-08)

- **`fastapi` 0.115.0 → 0.115.14** (misma serie menor, sin cambios de comportamiento: la suite
  completa pasa sin tocar código de la app). Sube `starlette` de 0.38.6 a 0.46.2, que cierra varias de
  las 17 vulnerabilidades que arrastraba el proyecto. Se probó subir más lejos (`fastapi` 0.141.1 +
  `starlette` 1.6.0, que resolvería el resto) pero **rompe el registro de rutas de la app**
  (`test_rutas_bloqueables.py` lo detectó de inmediato: las rutas alternativas del panel dejan de
  existir) — revertido. Con `no romper lo que ya está en uso` como prioridad, se deja en la versión
  segura y ya verificada; subir más allá exige una migración aparte, con tiempo para investigar qué
  cambió en el registro de routers entre esas versiones.
- **`pytest` 8.3.3 → 9.0.3** (solo dependencia de desarrollo, no viaja a producción): cierra su CVE sin
  ningún ajuste, suite completa sin cambios.
- `pyasn1`/`ecdsa` (transitivas de `python-jose`) siguen con sus CVEs: no alcanzables por el flujo real
  de JWT del proyecto (firma con HS256, no con curvas elípticas ni ASN.1 de certificados), y
  reemplazar `python-jose` es un cambio de más alcance, no incluido en esta tanda.

  **Actualización 2026-09-09**: cerrado en la 0.24.0 — se migró de `python-jose` a `PyJWT` (ver esa
  sección) y `pyasn1` subió a `0.6.4`. `pip-audit` pasó de 16 avisos en 3 paquetes a **9 avisos en 1
  solo paquete** (`starlette`, todos en código que este proyecto no usa: `FileResponse`,
  `StaticFiles`, `HTTPEndpoint` — ver el análisis de alcanzabilidad de la auditoría 2026-09-09,
  hallazgo 06-001). Próxima revisión: cuando se evalúe subir `fastapi`/`starlette` más allá de
  0.115.14/0.46.2 (bloqueado desde arriba: rompe el registro de rutas — ver `test_rutas_bloqueables.py`).
- **`react-router` 6.26.2 → 7.18.3**: cierra las 2 CVEs moderadas por completo (`npm audit
  --omit=dev` → 0 vulnerabilidades). El proyecto solo usa la API declarativa clásica
  (`BrowserRouter`/`Routes`/`Route`/`Navigate`/`NavLink`/`useNavigate`/`Outlet`), que v7 mantiene
  compatible — build sin cambios de código, y verificado en vivo en un despliegue real (nativo,
  una VM de pruebas): login, el flujo obligatorio de cambio de contraseña, navegación entre páginas con
  rutas anidadas, recarga directa de una URL profunda, la ruta protegida por rol (solo
  superadministrador) y logout, todo funcionando igual que antes.

### Corregido — actualización

- **`upgrade-docker.sh` (nuevo)**: backup previo de la base con `backup-database.sh`, trae el código
  nuevo descartando cambios locales sin commitear antes de cambiar de rama (mismo mecanismo de git que
  el fix de `install-nativo.sh` de más abajo), `docker compose up -d --build` y verificación de
  `/health` al final.
- **`upgrade-nativo.sh` (nuevo)**: mismo respaldo para el modo nativo, pero como script aparte de
  `install-nativo.sh` en vez de sumarle más lógica encima. Motivo: `install-nativo.sh` hace `git
  checkout`/`reset` sobre su propio checkout como parte de actualizar, y si la versión instalada
  difiere de la destino en esa misma lógica, bash sigue ejecutando en memoria el código viejo mientras
  los archivos de disco —el propio script incluido— ya cambiaron por debajo: el fix de checkout, la
  instalación de `pgvector` y el reinicio de servicios podían no llegar a aplicarse nunca, sin ningún
  error visible. `upgrade-nativo.sh` nunca se modifica a sí mismo: trae el código nuevo y recién
  entonces invoca, como proceso aparte, el `install-nativo.sh` ya actualizado. También purga
  `__pycache__` (gitignorado, así que `git clean` no lo toca) antes de reinstalar, para no dejar
  bytecode viejo sirviendo al proceso reiniciado.
- **`install-nativo.sh` ya no usa `systemctl enable --now` para arrancar Squid y el panel**:
  `enable --now` no reinicia un servicio que ya está activo, así que en una actualización el código
  quedaba escrito en disco pero el proceso viejo seguía corriendo, sirviendo la versión y las
  migraciones de antes sin ningún aviso. Ahora hace `enable` + `restart` explícito, que fuerza el
  reinicio siempre y también sirve para arrancar el servicio la primera vez.
- Bugs encontrados y corregidos probando en vivo el camino completo de actualización de `main` a esta
  versión, en dos contenedores de prueba (nativo y Docker) recién instalados desde cero — ver
  `docs/actualizacion.md`.

### Corregido — arranque cerrado en Docker

- **El proxy podía quedar con el `squid.conf` de fábrica indefinidamente, sin autenticación ni ACL
  provisional siquiera**: en Docker, el volumen compartido de `/etc/squid` puede llegar vacío y Docker
  lo autopobla con el `squid.conf` de fábrica que trae la propia imagen de Squid, antes de que el
  entrypoint de Squid alcance a pisarlo con el provisional. El chequeo que decide si hace falta aplicar
  la configuración definitiva (`_es_configuracion_provisional` en `app/main.py`) solo reconocía la
  provisional por su propio marcador, así que si el backend consultaba justo en esa ventana, el archivo
  no era ni uno ni el otro y el chequeo concluía "ya está aplicada" — sin programar ningún reintento, sin
  ningún aviso en los registros. Invertido el criterio: ahora se reconoce la definitiva por su propio
  marcador y se trata cualquier otra cosa —provisional, de fábrica, vacía— como pendiente de generar.
  Encontrado y verificado en vivo (3 corridas limpias seguidas) probando una instalación Docker desde
  cero en una ruta no estándar, una VM de pruebas, 2026-09-08.

---

## [0.21.0] - 2026-09-06

### Corregido

- **`docs/actualizacion.md`**: aclarado que `git pull` no reinstala archivos
  que `install-nativo.sh` coloca fuera del repo clonado (logrotate,
  cron.monthly, drop-ins de systemd) — con el comando exacto para ponerse
  al día tras 0.20.0.
- **Cada botón "Guardar" de Configuración** lleva ahora el mismo asterisco
  que ya usan ACLs, Reglas, Delay Pools, Kerberos y Grupos, en vez de
  depender solo del aviso general de la cabecera de la página.
- **La versión del login estaba escrita a mano** y se había desincronizado
  (mostraba "v0.6" con el proyecto en 0.20). Ahora se lee de `/health`, la
  misma fuente de verdad que ya usa el resto del proyecto.

---

## [0.20.0] - 2026-09-06

### Añadido

- **Aviso de "requiere Aplicar cambios" también en Usuarios, Grupos y
  Backup/Restore.** Se había cubierto ACLs, reglas, delay pools, proxy
  padre, Kerberos y ajustes generales; faltaban borrar un usuario del
  proxy (si estaba en un grupo), crear/borrar un grupo, y restaurar un
  backup o importar un `squid.conf`.
- **Rotación de logs mejorada**: los archivos rotados ahora se nombran por
  fecha (`access.log-20260906.gz`) en vez de por número de turno, viven en
  su propio directorio (`/var/log/squid/archive/`) separados del que Squid
  escribe activamente, y la retención local sube de 7 a 30 días.
- **Consolidación mensual de logs archivados**, aparte de la rotación
  diaria: el día 1 de cada mes junta los diarios ya archivados del mes
  anterior en un único archivo por tipo, para almacenamiento en frío. No
  afecta en nada al archivo activo que lee el panel ni a su rendimiento.

### Documentación

- `docs/actualizacion.md` y el `## Actualizar` del README (los 3 idiomas)
  solo mostraban comandos de Docker en varias secciones pese a cubrir
  también el modo nativo arriba — completado con el equivalente nativo en
  cada caso.
- `docs/configuration.md`: dos errores reales de LDAP diagnosticados
  contra un Active Directory real — `cd=` en vez de `dc=` en el Bind DN, y
  el contenedor `CN=Users` faltante cuando la cuenta no está en una OU
  propia (síntoma: "Sincronizar con AD" no trae a nadie, sin error).

---

## [0.19.0] - 2026-09-06

### Añadido

- **Kerberos/Negotiate validado de punta a punta contra un Active Directory
  real**, no solo la generación del keytab: un cliente Windows del dominio
  navegando por el proxy sin que el navegador pidiera usuario ni contraseña,
  confirmado en `access.log` con la identidad real del usuario. Dos huecos
  encontrados y resueltos sin ningún paso manual por consola:
  - El keytab que genera `ktpass -crypto All` incluye tipos de cifrado DES
    que MIT Kerberos 1.18+ (Ubuntu 24.04, Debian 12) ya no soporta,
    rompiendo la autenticación con `Bad encryption type`. Se quitan
    automáticamente al instalar el keytab.
  - Sin `/etc/krb5.conf`, la librería Kerberos del sistema rechaza por
    defecto RC4-HMAC, el tipo más común en un AD real. Se genera
    automáticamente (`/etc/squid/krb5.conf`) al aplicar cambios, con
    descubrimiento del KDC por DNS en vez de pedirlo a mano en el panel.
  - Instalación nueva: el instalador nativo configura solo la variable de
    entorno que Squid necesita para encontrar ese archivo; modo Docker la
    trae en la imagen. Una instalación nativa existente necesita un paso
    único documentado en
    [docs/instalacion-nativa.md](docs/instalacion-nativa.md).

---

## [0.18.0] - 2026-09-06

### Corregido

- **El script de setup para el Active Directory (Kerberos) no funcionaba en
  la práctica**, encontrado y corregido en una serie de pruebas reales
  contra un AD de laboratorio, no en revisión de código:
  - Windows bloquea por defecto cualquier `.ps1` sin firma digital. Se
    entrega ahora como `.zip` con un lanzador `Ejecutar.cmd` junto al
    script (que sigue ahí para revisar antes de correrlo).
  - `-mapuser` en formato UPN (`usuario@dominio`) fallaba con
    `DsCrackNames returned 0x5` porque una cuenta recién creada no tiene un
    `UserPrincipalName` real asignado. Cambiado a formato NetBIOS
    (`DOMINIO\usuario`).
  - El nombre de cuenta sugerido por defecto (`proxy`, tomado del FQDN) era
    demasiado genérico y chocaba con cuentas de otro origen. Cambiado a uno
    distintivo (`svc-squidmanager`).
  - El script pedía "la contraseña actual" de una cuenta existente, un
    concepto que no aplica: `ktpass` resetea la contraseña que se le pasa,
    no necesita la anterior. Corregido para pedir siempre una contraseña
    nueva, con confirmación explícita.
  - Una contraseña simple fallaba la política de complejidad del dominio
    recién dentro de `New-ADUser`, dejando además la cuenta creada a
    medias y deshabilitada. Ahora se valida antes, y una cuenta reutilizada
    se resetea y habilita explícitamente.
  - El aviso de `ktpass` sobre el SPN no siempre es benigno pese a lo que
    dice el propio mensaje: en una prueba real dejó el SPN sin registrar.
    Se registra ahora explícitamente, con un error claro si ya está en otra
    cuenta.

  Validado con una corrida completa desde cero en un AD de prueba limpio:
  cuenta creada, SPN mapeado sin warnings, keytab con los 5 tipos de
  cifrado, `setspn -L` confirma el SPN registrado.

---

## [0.17.0] - 2026-09-06

### Añadido

- **Script de PowerShell descargable para preparar el Active Directory**,
  desde la propia página de Kerberos (`GET /kerberos/ad-setup-script`). Antes
  la única ayuda para el lado Windows era la documentación manual
  ([docs/kerberos.md](docs/kerberos.md)), con el riesgo de copiar los pasos y
  olvidarse de cambiar el realm/FQDN de ejemplo por los propios. El script se
  genera con el Realm y el FQDN ya completados con lo guardado en el panel,
  crea la cuenta de servicio en el AD si hace falta y genera el keytab con
  `ktpass -crypto All`. No incluye ninguna contraseña: la pide por consola al
  correr y no la guarda en ningún lado. Se sirve con BOM UTF-8 para que las
  tildes y la ñ no salgan mal en PowerShell 5.1 (el que trae Windows Server
  por defecto, que sin BOM asume la codepage del sistema).

---

## [0.16.0] - 2026-09-06

Hallazgos de una instalación de prueba real en una VM de pruebas, con acceso al
servidor por SSH: cada uno se confirmó en vivo antes de corregirlo, no solo
sobre el código.

### Corregido

- **La recuperación de la clave admin que indicaba el README no funcionaba**
  si `ADMIN_INITIAL_PASSWORD` venía definida en el `.env`: el log solo
  registra que se usó esa variable, nunca el valor (a propósito, para no
  filtrar al log un secreto que ya está en otro sitio). Documentados los dos
  casos reales y la ruta correcta para cada uno.
- **`ufw allow 3128/tcp` no bastaba en una instalación nueva**: `ufw` viene
  inactivo por defecto en Ubuntu, así que la regla quedaba cargada sin
  ningún efecto hasta activarlo. Añadido `ufw enable` al paso post-instalación.
- **Con SSL Bump activo —el valor por defecto— «Aplicar cambios» siempre
  reiniciaba Squid por completo**, aunque el cambio fuera ajeno a TLS (una
  ACL, un delay pool): hasta ~60s de espera en instalación nativa, cortando
  conexiones activas y purgando la caché de credenciales de todo el mundo.
  Verificado en vivo (Squid 6.14) que `squid -k reconfigure` recarga el flag
  `ssl-bump` del `http_port` sin reiniciar el proceso, en las tres
  transiciones (activo sin cambios, desactivarlo, reactivarlo). Ahora
  reconfigure es el único camino salvo cuando cambia el puerto.
- **Kerberos: los campos de Realm/FQDN se podían editar con el check
  «Habilitar» desmarcado**, dando a entender que hacían algo cuando la
  configuración desactivada los ignoraba.
- **`ssl_bump_enabled` se editaba como texto libre**: un typo como «flase»
  pasaba la sanitización genérica y el generador lo trataba como `true` por
  defecto —justo lo contrario de lo que alguien tecleando «false» querría—.
  Ahora es un desplegable Sí/No en el panel, y la API rechaza cualquier
  valor que no sea `true`/`false` aunque llegue directo, sin pasar por la UI.

### Añadido

- **Requisito de swap documentado con poca RAM**: con 1GB de RAM (bajo el
  mínimo de 2GB) una instalación funcionó gracias al swap; sin él, el build
  del frontend puede terminar en OOM. Ahora está en los requisitos.
- **Aviso de qué «Guardar» requiere «Aplicar cambios» después**: el botón de
  la barra superior tardaba hasta 5s en reflejar un guardado reciente
  (sondea cada 5s), así que guardar y mirar de inmediato no mostraba nada
  distinto. Ahora se refresca al instante, y los formularios que sí
  necesitan «Aplicar cambios» (ACLs, reglas, delay pools, proxy padre,
  Kerberos, ajustes generales) lo marcan junto al botón de Guardar.

---

## [0.15.0] - 2026-09-06

Auditoría integral de seguridad, correctitud y rendimiento sobre la rama
`fix/auditoria-seguridad-agosto`, más una funcionalidad nueva (Kerberos) y
una segunda ronda de correcciones a partir de dos auditorías externas
independientes. Todo verificado en vivo contra el servidor nativo de
pruebas, no solo revisado sobre el código.

### Añadido

- **Autenticación Kerberos/Negotiate (SPNEGO) contra Active Directory**, con
  interfaz de configuración propia en el panel: activar/desactivar, realm,
  FQDN del proxy y subida/reemplazo/borrado del keytab. Guía completa en
  [docs/kerberos.md](docs/kerberos.md), incluido el hallazgo de que
  `ktpass` necesita `-crypto All` o el keytab generado en Windows no sirve.
- **Eximir de autenticación por dominio de destino.** Antes la única forma de
  dejar pasar tráfico sin credenciales (por ejemplo, telemetría de Windows
  Update o de un antivirus) era desactivar la autenticación para todo el
  proxy. Ahora se declara una lista de dominios de destino que no la exigen;
  se rechaza explícitamente un comodín que eximiría un TLD entero (`.com`,
  no solo `foo.com`).
- **Retención del registro de auditoría (`audit_log`).** Quién cambió qué
  ajuste y cuándo no tenía límite y crecía sin parar. Se purga por fuera del
  panel, igual que el backup, con un script (`scripts/purge_audit_log.py`)
  documentado para cron en ambos modos de despliegue — ver
  [docs/production.md](docs/production.md).
- **Integración continua** (`.github/workflows/ci.yml`): la suite de tests
  del backend corre en cada push sobre Python 3.11 y 3.12, más auditoría de
  dependencias del backend (`pip-audit`, informativa) y del frontend
  (`npm audit`, bloqueante desde severidad alta). Antes la única red de
  seguridad era que alguien se acordara de correr `pytest` a mano.
- `/health` devuelve también el hash corto del commit desplegado
  (`{"status", "version", "commit"}`), útil para confirmar qué código corre
  de verdad en un servidor tras un despliegue.

### Corregido — rendimiento (origen: reportes de usuarios de que el panel «se nota lento»)

- **Aplicar cambios de Squid bloqueaba el panel entero para todos los
  usuarios**, hasta 33 segundos medidos en vivo: `apply_squid_config` es
  síncrona y se llamaba directamente desde una ruta `async`, así que
  congelaba el único event loop de FastAPI mientras corría — cualquier otra
  petición, de cualquier otro usuario, esperaba en la cola. Con el fix
  (`run_in_threadpool`) la misma prueba concurrente baja a 19 ms. El mismo
  patrón se corrigió en la ruta de altas/bajas de usuarios de grupo.
- **El listado y las estadísticas de logs re-escaneaban el fichero entero en
  cada petición**, y el panel de Logs sondea cada 5 segundos: caché con TTL
  de 3 segundos (mismo patrón ya usado en `metrics_service.py`) para no
  repetir el trabajo dentro de una misma ventana de refresco. De paso,
  también se movieron esos endpoints a threadpool.

### Corregido — seguridad y correctitud

- **`psycopg[binary]==3.2.3` fue retirado de PyPI**: cualquier instalación
  nueva fallaba en `pip install`, aunque los entornos ya instalados antes lo
  siguieran usando sin avisar. Subido a 3.2.13 (verificado con una
  instalación limpia).
- `python-jose`, `jinja2` y `python-multipart` actualizados a la versión más
  reciente de la misma librería (sin cambiar de dependencia). `pip-audit`
  bajó de 26 CVEs en 6 paquetes a 17 en 4 — los que quedan corresponden a
  `fastapi`/`starlette` y a la migración de `python-jose` a otra librería,
  ambos pospuestos deliberadamente a una decisión aparte por el alcance del
  cambio.
- **`DATABASE_URL` ya no tiene un valor por defecto con pinta de contraseña
  real.** Si falta, el backend no arranca y lo dice claro, en vez de
  arrancar silenciosamente contra una URL de ejemplo.
- Restaurar un backup rechazaba backups válidos que traían ACLs y reglas
  nuevas sin ningún grupo (faltaba un `db.flush()` antes de la consulta que
  los necesitaba ya guardados) y trataba valores vacíos legítimos como
  error de validación.
- `PUT` de un delay pool con `parameters: null` devolvía un 500 sin manejar
  en lugar de un 400 explicativo.
- El escape del filtro LDAP vivía duplicado en dos ficheros; ahora es una
  única función, con una prueba que detecta si alguna copia se
  desincroniza.
- El `flush` previo a `_sync_passwd()` estaba repetido en tres sitios que
  llaman a la función y faltaba en uno (`reset_password`) — la misma clase
  de bug que ya había causado una regresión anterior. Se movió el `flush`
  dentro de la propia función.

### Corregido — hardening del propio despliegue nativo

- **`git rev-parse` fallaba al invocarse como el usuario de servicio** (no
  root) por la protección de «dubious ownership» de git — `/health` mostraba
  `"commit": "desconocido"` en vez del hash real. El instalador nativo ahora
  marca el repositorio como seguro para ese usuario
  (`git config --system --add safe.directory`).
- **El script de purga de `audit_log` fallaba invocado a mano o desde
  cron** (`Field required: DATABASE_URL`): systemd inyecta las variables de
  entorno solo al proceso que arranca con `EnvironmentFile=`, no a lo que se
  ejecuta aparte. Documentado el cron con `.env` cargado a mano antes de
  llamar al script.
- `install-nativo.sh` no tenía el bit de ejecución en el repositorio.

### Documentación

- Corregido «27 tipos de ACL» → **29** en README y `docs/configuration.md`:
  la tabla no incluía `srcdom_regex`, que sí existe en el código.
  Reformulada la frase «escalable y modular» para reflejar que el diseño es
  de un único proceso por instancia — ver la sección nueva en
  [docs/production.md](docs/production.md) sobre por qué no se le añaden
  `--workers`.
- Corregido el mismo mensaje de log desactualizado en README y en la guía
  de instalación (en, pt): Squid ya no anuncia «Accepting HTTP Socket
  connections» sino la versión con SSL bump.

### Infraestructura del repositorio

- `.gitattributes` (`eol=lf`) para que un `commit` hecho desde Windows deje
  de introducir CRLF en scripts pensados para Linux — causa raíz de un
  problema que venía repitiéndose.
- Portabilidad de la suite de tests a Windows para desarrollo local: se
  corrige un bug real de paso (`iter_lines_reverse` no recortaba `\r`) y se
  marcan como `skip`/`skipif` los dos casos que dependen de un sistema de
  ficheros o de un módulo exclusivos de Unix (`chmod` POSIX, `import
  syslog`). 223 tests pasan en Linux, 210 pasan + 2 se omiten en Windows —
  la diferencia son justo esos dos casos.

### Pendiente, deliberadamente fuera de esta release

- Migrar de `python-jose` a otra librería de JWT (`PyJWT`/`authlib`): solo
  se actualizó de versión, no de librería — es un cambio de mayor alcance
  que requiere su propia decisión.
- Endurecer el acceso al socket de Docker (`docker-socket-proxy` o
  namespace aislado) — ya documentado como riesgo aceptado en
  [docs/production.md](docs/production.md#6-docker-socket).

---

## [0.14.0] - 2026-08-29

### Añadido

- **Despliegue sin Docker.** SquidManager puede instalarse con Squid, el panel,
  PostgreSQL y nginx corriendo como servicios del sistema, mediante
  `install-nativo.sh`. Para redes donde la política interna no permite Docker, o
  para un equipo que ya hace de proxy y donde una capa de contenedores sobra. El
  modo se elige con `DEPLOY_MODE` y **por defecto sigue siendo `docker`**: una
  instalación existente no cambia de comportamiento al actualizar. Guía completa
  en [docs/instalacion-nativa.md](docs/instalacion-nativa.md).
- **Adaptador de runtime.** El panel necesitaba seis cosas del proceso de Squid
  —recargarlo, reiniciarlo, validar una configuración, saber si está vivo, leer
  sus contadores y hacer efectivo un cambio de puerto— y las pedía hablando
  directamente con el daemon de Docker. Ahora viven detrás de una interfaz con
  dos implementaciones, y el resto del código no sabe dónde corre Squid.
- **El instalador nativo usa `squid-openssl`, no `squid`.** El paquete a secas
  es la variante GnuTLS: sin SSL bump y sin generador de certificados. Con
  `squid-openssl` (6.14, más nueva que la que se compila en la imagen) no hace
  falta compilar nada, y las actualizaciones de seguridad llegan por `apt`.
- **El panel corre sin root en modo nativo**, con usuario propio y un sudoers de
  tres órdenes literales, sin comodines. Es bastante menos de lo que concede
  montar el socket de Docker, que es lo que exige el otro modo.
- **Panel en español, inglés y portugués**, seleccionable desde el menú lateral.
  La clave de cada texto es el propio texto en español, al estilo de gettext:
  así lo que falte por traducir sale en español y no como un identificador
  interno. 453 cadenas del panel, 409 traducidas a los dos idiomas; las 44
  restantes son comandos, directivas de Squid y ejemplos de configuración, que
  son iguales en los tres idiomas.
- **Los mensajes de la API también se traducen**, guiándose por
  `Accept-Language`. Traducir solo el panel dejaba una aplicación que estaba en
  inglés hasta que algo fallaba y entonces contestaba en español, justo en el
  momento de más fricción. Se resuelve en un único manejador de excepciones y no
  en los 60 sitios donde se lanzan los mensajes.
- **Las páginas de error del proxy en 203 idiomas** en modo nativo, vía
  `squid-langpack`. Son las que ve el usuario final, y Squid ya elegía el idioma
  por el `Accept-Language` de cada navegador. Detalles en
  [docs/idiomas.md](docs/idiomas.md).
- **Las métricas se sirven también bajo `/api/panel`.** Ver más abajo.

### Cambiado

- **En modo nativo el puerto vive en el `squid.conf`.** No hay mapeo que
  traducir, así que Squid escucha directamente donde diga el panel y cambiar de
  puerto es reescribir el fichero y reiniciar el servicio: las ~250 líneas que
  recreaban el contenedor no hacen falta ahí.
- Los ficheros con secretos que el panel escribe para Squid pasan de modo 600
  con `chown` a **640 con grupo `proxy`**. El conjunto de quien puede leerlos es
  el mismo —root, el panel y Squid—, pero así funciona también cuando el panel
  no es root y no puede hacer `chown`.
- El uid del usuario `proxy` **se resuelve del sistema** en lugar de darlo por
  supuesto en 13. Es lo habitual, pero si el usuario no existe cuando se instala
  el paquete de Squid se crea con el primer id libre.
- Varios mensajes de error **dependen ahora del modo de despliegue**: mandaban a
  reconstruir la imagen o a reiniciar el contenedor, cosas que en una
  instalación nativa no existen.
- El texto del certificado CA en el panel deja de dar por hecho que el
  despliegue es Docker.

### Seguridad

- **El proxy ya no queda abierto a la red local recién instalado.** El
  `squid.conf` de arranque que escribían el instalador nativo y el entrypoint de
  Docker permitía `10.0.0.0/8`, `172.16.0.0/12` y `192.168.0.0/16` **sin una sola
  línea `auth_param`**. Comprobado en una instalación limpia: HTTP 200 a través
  del proxy sin credenciales, y también con un usuario inexistente. La
  configuración que sí autentica solo se escribía cuando alguien entraba al panel
  y pulsaba «Aplicar cambios», y nada en la instalación decía que hubiera que
  hacerlo: quien instalaba y se iba dejaba un proxy abierto sin saberlo.

  Ahora los dos arranques niegan todo salvo `localhost`, y el backend aplica él
  solo la configuración definitiva en cuanto levanta, reintentando en segundo
  plano (en Docker la primera vez Squid tarda, porque compila desde fuente). El
  instalador espera a que aparezca `auth_param` y avisa si no llega. Pruebas
  nuevas impiden que un fichero de arranque vuelva a permitir la LAN.

### Corregido

- **`/health` devolvía 200 con el HTML del panel.** nginx no definía una regla
  para esa ruta, así que caía en el catch-all de la SPA: `/health` y
  `/esto-no-existe` daban exactamente la misma respuesta. Un monitor apuntado a
  `http://servidor:3000/health` habría visto verde para siempre, también con el
  backend muerto. Las dos configuraciones de nginx —la del instalador nativo y
  la de la imagen del frontend— tenían el mismo hueco.
- **Crear un usuario del proxy cortaba el servicio unos 200 ms.** La ruta
  llamaba a `squid -k reconfigure` tras escribir el htpasswd, y eso reinicia los
  helpers de autenticación. El síntoma era desconcertante: crear el primer
  usuario, probar a navegar y encontrarse un «Failed to connect» que al
  reintentar funcionaba. La recarga no servía para nada, y se comprobó por
  partida doble: el helper abre el fichero de contraseñas en cada petición (un
  usuario escrito a mano entra sin tocar Squid), y `reconfigure` **no** purga la
  caché de credenciales (un usuario borrado seguía navegando después de un
  reconfigure, y solo dejaba de hacerlo tras el reinicio completo). Quitar el
  acceso sigue reiniciando Squid con `purge_credentials()`, que es lo único que
  funciona.
- **El instalador nativo moría en el paso 4 sin DNS.** Al terminar el `apt`,
  `needrestart` reinicia `systemd-resolved`, y el `git clone` que va justo
  después fallaba con «Could not resolve host: github.com», dejando la máquina a
  medias. Pasó a la primera en una instalación limpia sobre Ubuntu 24.04. Ahora
  `needrestart` queda suspendido durante la instalación y el clon se reintenta
  cinco veces.
- **`PROXY_PORT` desaparece del `.env` en modo nativo.** Lo lee únicamente
  `docker-compose.yml`, para publicar el puerto del contenedor; en una
  instalación del sistema el puerto vive en el `squid.conf` y nadie consultaba
  esa variable. Quedaba con el valor de la instalación en cuanto se cambiaba el
  puerto desde el panel: una segunda copia que solo podía mentir.
- **La comprobación final del instalador daba un falso aviso.** Al aplicarse
  sola la configuración definitiva —que lleva SSL Bump y exige reinicio— Squid
  pasa unos segundos arrancando, y el instalador lo veía ahí y anunciaba que no
  estaba activo.

- **El dashboard se quedaba en «Cargando métricas…» para siempre.** La petición
  salía del código pero nunca llegaba al servidor: cero líneas en el log de
  nginx mientras el endpoint respondía en 5 ms. Lo bloqueaba el propio
  navegador, porque la URL `/api/metrics/dashboard` contiene «metrics», una
  palabra que uBlock, AdGuard y los escudos de Brave cortan por defecto al
  asociarla a telemetría. Como la petición no llega a salir, en el servidor no
  queda ni rastro, y el `.catch(console.error)` del dashboard se tragaba el
  error: no había nada que explicara el fallo.

  Quien administra un proxy es justo quien suele llevar bloqueador, así que era
  un fallo del producto esperando a ocurrirle a cualquiera. Las métricas se
  sirven ahora también bajo `/api/panel`, que es la ruta que usa el panel web;
  `/api/metrics` se conserva intacta para quien consuma la API desde fuera, que
  no es un navegador con extensiones.
- **Crear usuarios fallaba en la instalación nativa.** El backend genera el hash
  de cada usuario del proxy invocando `htpasswd`, que viene en `apache2-utils`,
  y el instalador nativo no lo incluía. La instalación terminaba diciendo que
  todo había ido bien y el fallo aparecía mucho después, al crear el primer
  usuario. El instalador ahora **comprueba los binarios que el backend ejecuta**
  y se detiene si falta alguno, en lugar de dar por buena una instalación
  incompleta.
- La prueba del cambio de puerto afirmaba el comportamiento de Docker sin fijar
  `DEPLOY_MODE`, así que pasaba o fallaba según el entorno donde se ejecutara.
  Ahora fija el modo, y se añade la prueba contraria para el modo nativo.

### Documentación

- **El README no dejaba claro que hubiera dos modos de instalación.** La
  sección de instalación empieza ahora eligiendo modo, con una tabla que
  compara los dos, y cada camino es autocontenido: sus propios pasos, su propia
  URL de acceso y su propio primer inicio de sesión. Antes el apartado «Primer
  acceso» daba solo la orden de Docker (`docker compose logs backend`), que en
  una instalación nativa no existe. El subtítulo del proyecto y la descripción
  también daban a entender que Docker era obligatorio.
- Los tres README llevan un recuadro con la documentación disponible en
  español, inglés y portugués.

### Pruebas

- `frontend/package.json` declara `engines.node >= 18.18`. Ubuntu 24.04 trae
  Node 18.19 y nada fijaba la versión: el día que Vite subiera a una que
  exigiera Node 20, las instalaciones nativas romperían sin motivo aparente.

De 127 a **162**, y pasan en los dos modos de despliegue. Las nuevas cubren la
elección del runtime, el puerto que acaba en el `squid.conf` en cada modo, el
contrato de formato de las métricas entre ambos, la traducción de los mensajes,
que el panel no pida rutas que un bloqueador pueda cortar, y que el instalador
nativo traiga todos los binarios que el código invoca.

---

## [0.13.0] - 2026-08-25

### Añadido
- **Grupos exentos de la interceptación de HTTPS** (casilla «No interceptar el
  HTTPS de este grupo», migración `0012`). Hay equipos donde no se puede
  instalar el certificado —móviles personales, BYOD— y herramientas que se
  rompen al interceptarlas: git, npm, docker y cualquier aplicación con
  *certificate pinning*. Hasta ahora la única salida era desactivar la
  interceptación para todo el mundo.
- **La exención no libra del filtrado.** El bloqueo por dominio actúa sobre el
  SNI, antes de descifrar, así que sigue aplicándose a los miembros del grupo.
  Lo que se pierde en ellos es la inspección de la URL completa y del
  contenido. Siguen autenticándose y quedando registrados.
- Los grupos exentos se marcan con una insignia en el panel, para verlos de un
  vistazo.

### Cambiado
- **La plantilla del `squid.conf` se reordena**: el bloque de autenticación
  pasa por delante del de SSL Bump. Squid lee la configuración de arriba abajo
  y no admite una ACL de usuario mientras no exista un esquema de
  autenticación: declarada antes, aborta el arranque con `Invalid ACL` y el
  proxy se queda sin servicio. Verificado que el cambio de orden no altera nada
  del comportamiento anterior.

### Notas
- Probado en ejecución, no solo generando el fichero: con dos usuarios, el no
  exento aparece en el registro con su petición descifrada (`GET https://…`) y
  el exento solo como `TCP_TUNNEL/200 CONNECT`, que es la señal de que el
  tráfico pasó cifrado de extremo a extremo.

---

## [0.12.1] - 2026-08-25

### Corregido
- **Dos SquidManager encadenados se cortaban entre sí.** Todas las
  instalaciones se llamaban `squidmanager`, y Squid rechaza como bucle de
  reenvío cualquier petición cuya cabecera `Via` ya lleve su propio nombre. El
  proxy de arriba veía su nombre en el tráfico que le mandaba el de abajo y lo
  denegaba con un `403 Acceso Denegado` que no mencionaba la causa; solo
  aparecía en el `cache.log`, como `WARNING: Forwarding loop detected`.
  Las instalaciones nuevas reciben un `visible_hostname` con sufijo único.
- El síntoma despistaba: **HTTP fallaba y HTTPS funcionaba**, porque el tráfico
  HTTPS viaja dentro del túnel y esa cabecera no se inspecciona. Parecía un
  problema de HTTPS cuando era justo al revés.

> Si vienes de una instalación anterior, tu `visible_hostname` sigue siendo
> `squidmanager`. Cámbialo en Configuración → General si vas a encadenar
> proxies.

---

## [0.12.0] - 2026-08-25

### Añadido
- **Se puede desactivar la interceptación de HTTPS** (ajuste
  `ssl_bump_enabled`, migración `0011`). Squid solo puede interceptar HTTPS una
  vez en una cadena de proxies: si dos lo hacen, el de arriba recibe la
  petición descifrada dentro de un túnel que él mismo cifró y la rechaza con un
  `403` que no explica nada. Activado por defecto, que es el comportamiento de
  siempre; se apaga en el proxy que no vaya a filtrar.
- **Orígenes exentos de autenticación** (ajuste `trusted_sources`, migración
  `0010`). Un proxy de arriba no puede pedir credenciales al de abajo —dentro
  de un túnel TLS no hay forma de negociar un 407—, así que necesita confiar en
  él por su dirección. La exención se emite **antes** de exigir credenciales;
  puesta después no serviría, porque a esas peticiones no se les llegaría a
  preguntar. Rechaza `0.0.0.0/0`.
- **Certificado CA del proxy padre** (`ca_cert`, migración `0009`), con carga
  desde archivo. Necesario cuando el padre también intercepta HTTPS: sin él,
  Squid rechaza su certificado por autofirmado
  (`X509_V_ERR_SELF_SIGNED_CERT_IN_CHAIN`) y no carga ninguna web HTTPS.

### Notas
- Encadenar dos SquidManager funciona ahora de punta a punta. Verificado con
  dos instalaciones reales: el registro del de abajo muestra `FIRSTUP_PARENT`
  en HTTP y HTTPS, y responden tanto sitios normales como los que redirigen.
- El README documenta el reparto de papeles en una cascada: quién intercepta,
  quién autentica y qué se pierde al dejar de interceptar (el filtrado por
  dominio dentro de HTTPS; el bloqueo por SNI se mantiene, porque actúa antes
  de descifrar).

---

## [0.11.0] - 2026-08-25

### Añadido
- **Salida a Internet a través de otro proxy** (tabla `parent_proxy`, migración
  `0008`, página «Proxy padre»). En muchas empresas el cortafuegos cierra la
  salida directa y todo el tráfico tiene que pasar por el proxy corporativo;
  sin esta opción, SquidManager no se podía desplegar en esas redes. Apagado
  por defecto: la salida sigue siendo directa mientras no se active.
- **Autenticación opcional** contra el padre. Muchos proxies internos no piden
  credenciales, así que los campos se dejan vacíos; la contraseña se enmascara
  al devolverla al panel, igual que la de enlace de LDAP.
- **Comprobación real antes de aplicar**, que distingue las cuatro formas de
  fallar porque cada una se arregla distinto: no se llega al padre, pide
  credenciales que no se le han dado, las rechaza, o exige un método de
  autenticación que Squid no puede presentar. Un padre inalcanzable no degrada
  la navegación: la corta entera y para todos a la vez.
- **Aviso explícito ante NTLM o Kerberos.** Squid solo sabe presentar
  autenticación básica a un padre. Si el proxy corporativo exige otra cosa
  —habitual cuando está integrado con Active Directory— la prueba lo dice en
  lugar de dejar a alguien buscando la combinación correcta de usuario y
  contraseña durante una tarde.
- **Destinos que no pasan por el padre** (`always_direct`), para la intranet.
- **Opción «no intentar nunca la salida directa»** (`never_direct`), activada
  por defecto: si el cortafuegos la bloquea, intentarla solo añade una espera
  antes de fallar igual.
- 22 pruebas, incluidas las de cada forma de fallar y la de que las
  credenciales viajen realmente en la petición.

### Notas
- La contraseña del proxy padre acaba escrita en el `squid.conf` en texto
  plano. Es una limitación de Squid, no del diseño: conviene usar una cuenta de
  servicio con los permisos justos.
- Para comprobar que el tráfico sale por el padre, la última columna del
  registro de accesos pasa de `HIER_DIRECT` a `FIRSTUP_PARENT`.

---

## [0.10.1] - 2026-08-25

### Corregido (el backend se quedaba sin logs)
- **Las migraciones dejaban muda a la aplicación.** Alembic reconfigura el
  logging al arrancar sus migraciones, y `fileConfig()` desactiva por defecto
  todos los loggers que no aparezcan en el `alembic.ini` —donde solo están
  `root`, `sqlalchemy` y `alembic`—. Como las migraciones corren durante el
  arranque del backend, a partir de ese punto **no se registraba nada más**:
  ni «Migraciones aplicadas», ni la contraseña del administrador recién
  creado, ni el «Application startup complete» de uvicorn, ni las peticiones
  atendidas, ni ningún error posterior en producción. El síntoma engañaba: el
  log se cortaba siempre en medio de Alembic y parecía que el backend se
  hubiera colgado, cuando seguía funcionando con normalidad.
- **Y el nivel de log quedaba en WARN.** Aunque los loggers ya no se
  desactiven, `fileConfig()` aplica el nivel del `alembic.ini` al logger raíz.
  Como la aplicación registra sus avisos con `logger.info()`, seguían
  descartándose por nivel. Se restaura a INFO al terminar de migrar.
- Consecuencia práctica: **la contraseña inicial del administrador era
  inaccesible**. Se generaba, se guardaba, pero el mensaje que la mostraba
  nunca llegaba al log, así que el comando que documentábamos para leerla no
  devolvía nada. En una instalación nueva era imposible entrar al panel sin
  fijar `ADMIN_INITIAL_PASSWORD` a mano.

### Cambiado (resumen del instalador)
- **El instalador espera a que el backend arranque y muestra la contraseña del
  administrador** en el resumen final. Antes remitía a
  `docker compose logs backend | grep …`, que no devuelve nada si el backend
  todavía no ha terminado —o si ha fallado—, y no había forma de distinguir un
  caso del otro. Si el backend no llega a arrancar, el instalador ahora lo dice
  y termina con error, en lugar de dar un resumen optimista.
  > Esto revierte a propósito la decisión de no imprimir credenciales. El
  > equilibrio cambia porque la contraseña ya está en el log del contenedor,
  > al alcance de quien pueda usar Docker, y porque es de un solo uso: el panel
  > obliga a cambiarla al entrar. El resumen avisa de que queda en el historial
  > de la terminal.
- **El resumen mandaba a una URL que no existe.** Anunciaba
  `API docs: http://localhost:8000/docs`, pero el puerto 8000 no se publica al
  host y `/docs` solo se sirve con `DEBUG=true`. Línea eliminada.
- **Los puertos del resumen salen del `.env`**, en lugar de estar fijos a 3000
  y 3128: quien cambiara `WEB_PORT` o `PROXY_PORT` recibía direcciones
  equivocadas. La del proxy usa además la IP del servidor, no `localhost`.
- Se añade el siguiente paso para filtrar HTTPS: instalar el certificado CA en
  los equipos cliente, con la ruta del panel donde descargarlo.

### Corregido (reinstalación sobre datos anteriores)
- **Reinstalar dejaba el backend en un bucle de reinicios imposible de
  diagnosticar.** Si sobrevivía el volumen de PostgreSQL de una instalación
  previa, el instalador generaba una `DB_PASS` nueva que la base ya creada
  ignora —`POSTGRES_PASSWORD` solo se aplica al inicializarla vacía—, así que
  el backend no podía entrar. Lo que veía el usuario era un volcado de más de
  cien líneas de SQLAlchemy con la causa enterrada en la penúltima, y un
  contenedor que aparecía como pausado. Es fácil de provocar sin saberlo:
  Compose nombra los volúmenes por el directorio del proyecto, de modo que dos
  instalaciones en rutas distintas con la misma carpeta comparten los datos.
- `install.sh` ahora comprueba si existe ese volumen antes de generar un `.env`
  nuevo, y se detiene explicando las dos salidas (empezar de cero borrando los
  datos, o recuperar el `.env` anterior) en lugar de dejar el sistema a medias.
- El backend traduce los fallos de conexión con la base a un mensaje legible
  que apunta a la causa probable, en vez de morir con el volcado entero.

### Corregido (instalador)
- **`install.sh` instalaba siempre en `/opt/squid-manager`, ignorando desde
  dónde se ejecutara.** Quien clonaba el repositorio en otra ruta y lanzaba
  `./install.sh` acababa con dos copias: el instalador descargaba una segunda a
  `/opt` y trabajaba allí, dejando el clon original sin usar y sin avisar de
  nada. Si además ese clon tenía cambios propios, se ignoraban en silencio.
  Ahora, si el script se ejecuta desde dentro de un clon, se instala ahí mismo;
  si se ejecuta suelto, sigue usando `/opt/squid-manager`; y se puede imponer
  la ruta con `INSTALL_DIR=/donde/sea ./install.sh`.
- La copia de seguridad ante cambios locales sin confirmar se creaba siempre en
  `/opt/squid-manager-backup-…`, aunque la instalación estuviera en otro sitio.
  Ahora se deja junto al proyecto que respalda.

### Documentación
- **Las dos formas de instalar están ahora explicadas como tales.** El
  repositorio traía un `install.sh` que no se mencionaba en ninguna parte del
  README, mientras la sección de instalación describía el método manual sin
  decir que existía una alternativa. Ahora ambas aparecen comparadas, con lo
  único que las diferencia de verdad: el instalador fija la ruta
  (`/opt/squid-manager`) y rellena la configuración; la manual te deja elegir
  la ruta pero exige ajustarla a mano.
- **`PROJECT_DIR` se documenta donde hace falta**: en los pasos de instalación,
  no solo en el `.env.example`. Es el ajuste que más se olvida porque el
  sistema arranca igual sin él, y el único síntoma aparece mucho después
  —cambiar el puerto desde el panel deja de tener efecto tras el siguiente
  `docker compose up -d`—, cuando ya nadie lo relaciona con la instalación.
- Se recuerda abrir el puerto del proxy en el firewall al terminar de
  instalar. No lo hace ni el instalador ni el panel.

### Corregido
- **El ajuste `dns_v4_first` no hacía nada y se ha retirado** (migración
  `0007`). La directiva está obsoleta desde Squid 5 y la 6 la rechaza al
  arrancar: se guardaba, se escribía en el `squid.conf` y Squid la descartaba
  dejando un `ERROR` en su log. Se ofrecía en el panel una opción sin efecto.
  Quien necesite priorizar IPv4 tiene que hacerlo por otra vía (que el servidor
  DNS no devuelva registros AAAA, o desactivar IPv6 en el contenedor).
- **La validación daba por buena una configuración con directivas obsoletas.**
  `squid -k parse` avisa por `ERROR` de una directiva que no reconoce pero
  termina con éxito, y solo se miraba el código de salida. Ahora también se
  revisan las líneas de error de la salida, así que una directiva obsoleta o
  desconocida se detecta al aplicar en lugar de quedar escrita sin efecto. Es
  la comprobación que habría evitado el fallo anterior.

---

## [0.10.0] - 2026-08-24

### Añadido
- **Servidores DNS propios para las consultas de Squid** (ajuste
  `dns_nameservers`, migración `0006`). Squid resuelve los nombres por su
  cuenta, así que ahora se le puede indicar a qué servidores preguntar: sirve
  para que la navegación del proxy herede el filtrado de un Pi-hole, un AdGuard
  o el DNS interno de una empresa. Vacío por defecto, que es el comportamiento
  de siempre (la resolución del sistema).
- **Comprobación real del servidor antes de aplicar.** No se valida solo el
  formato: se le envía una consulta DNS y se espera respuesta. Si no contesta,
  rechaza la consulta o responde sin resultados, el cambio se rechaza y no se
  toca el `squid.conf`. Un servidor inalcanzable aquí no rompe una web: deja al
  proxy sin resolver ningún nombre, todas las webs caen a la vez y el síntoma
  no apunta a la causa.
- **Botón «Probar» junto al campo**, que consulta los servidores sin guardar
  nada, para verificarlos antes de comprometerse.
- ~~Ajuste `dns_v4_first`: consultar IPv4 antes que IPv6.~~ **Retirado en
  0.10.1**: la directiva está obsoleta en Squid 6 y el ajuste no surtía efecto.
- 21 pruebas nuevas, incluidas las de un servidor que rechaza la consulta
  (RCODE 5) y otro que responde sin resultados: dos formas de fallar que un
  simple "¿hay algo escuchando en el puerto 53?" daría por buenas.

### Notas
- `dns_nameservers` solo acepta direcciones IP, no nombres de host: Squid tiene
  que poder preguntar sin resolver nada primero. Se rechaza al guardar, para
  que el error salga junto al campo que lo provoca.
- Squid **reparte** las consultas entre todos los servidores de la lista, no
  los usa como respaldo. Añadir un DNS público junto a un Pi-hole deja pasar
  sin filtrar la fracción de consultas que le toquen al público. Para que todo
  pase por el filtro, hay que dejar un único servidor. Queda documentado en el
  README porque es contraintuitivo.

---

## [0.9.0] - 2026-08-24

El cambio de puerto del proxy desde el panel dejaba el sistema en un estado que
parecía correcto y se rompía más tarde, sin aviso. Esta versión rehace el
mecanismo para que el puerto viva en un solo sitio.

### Corregido
- **El cambio de puerto no sobrevivía a un `docker compose up -d` ni a un
  reinicio de la máquina.** El puerto vivía en dos sitios: el `http_port` del
  `squid.conf` (generado desde la base de datos) y el mapeo de puertos de
  Docker (que sale del `.env`). Al cambiarlo desde el panel se recreaba el
  contenedor con el puerto nuevo, pero **nadie actualizaba el `.env`**. El
  sistema funcionaba hasta la siguiente recreación, momento en el que Docker
  volvía a publicar el puerto viejo —donde Squid ya no escuchaba— y el proxy
  quedaba inalcanzable desde fuera. El `.env.example` documentaba el fallo como
  si fuera parte del uso normal ("si cambias el puerto en el panel, actualiza
  también `SQUID_PORT` aquí").
- **El healthcheck daba «sano» con el proxy caído.** `squid -k check` solo
  comprueba que el proceso vive, no que acepte conexiones, así que un
  contenedor publicando un puerto donde Squid no escuchaba figuraba como sano
  mientras nadie podía navegar. Ahora también se comprueba que el puerto
  responda.
- **La recreación del contenedor perdía en silencio la configuración del
  compose.** Se reconstruía a mano con el SDK de Docker copiando campo a campo
  (imagen, volúmenes, red, etiquetas), de modo que cualquier opción del
  `docker-compose.yml` que no estuviera en esa lista desaparecía al cambiar el
  puerto. Ahora se recrea con `docker compose up -d`, que aplica el fichero
  entero. El camino anterior se conserva solo como reserva.
- El docstring de `POST /api/squid/apply` afirmaba que la recreación se hacía
  con `docker compose up -d` cuando en realidad usaba el SDK.

### Cambiado
- **El puerto del proxy vive ahora en un único sitio: `PROXY_PORT` del `.env`.**
  Squid escucha siempre en el 3128 interno del contenedor y ese valor es el que
  Docker publica hacia fuera (`"${PROXY_PORT}:3128"`). Al no haber dos copias,
  no pueden desincronizarse. El `http_port` de la base de datos pasa a
  significar «puerto publicado» y ya no llega al `squid.conf`.
- Al cambiar el puerto, el backend escribe el `.env` (de forma atómica, para no
  corromper un fichero que contiene la contraseña de la base de datos y la
  clave de firma de los JWT) y recrea el contenedor con Compose. El `.env` se
  sincroniza además en cada «Aplicar cambios», de modo que una instalación
  antigua o una edición manual se corrigen solas.
- `SQUID_PORT` desaparece del `.env`: ya no hay un puerto interno configurable.
- La imagen del backend incluye el cliente de Docker y el plugin de Compose, y
  el proyecto se monta en la misma ruta absoluta que tiene en el host (variable
  `PROJECT_DIR`, que `install.sh` rellena) para que Compose calcule las mismas
  rutas que calcularía desde fuera.

### Añadido
- Verificación de que Docker publica de verdad el puerto esperado después de
  recrear el contenedor, en lugar de dar por buena la operación.
- 9 pruebas del cambio de puerto, incluida la que fija el diseño: con
  `http_port = 9999` en la base de datos, el `squid.conf` generado sigue
  diciendo `http_port 3128`. Si esa prueba falla, el puerto ha vuelto a vivir
  en dos sitios.
- El README documenta que **el firewall del servidor no se abre solo** al
  cambiar el puerto. Es la causa más habitual de "cambié el puerto y dejó de
  funcionar": Squid escucha bien, pero los clientes no llegan y la conexión se
  queda colgada sin mensaje de error.

---

## [0.8.0] - 2026-08-23

Continuación de la prueba funcional completa: exportación de logs en más formatos, reenvío opcional a syslog externo, y corrección de la página de Auditoría (que hasta ahora solo reconocía la mitad de las entidades y acciones reales que genera el backend).

### Corregido
- **Iconos de descarga sin tamaño en Registros, Backup y Certificado**: `<IconDownload />` usado fuera de las clases `.btn`/`.stat-icon` (que dan tamaño implícito) se renderizaba al tamaño por defecto del navegador, ~300x150px. Corregido con clases de tamaño explícitas en los 6 casos.
- **Etiquetas "Total entradas" / "Mostrando: N filtradas" en Registros**: implicaban que la segunda era un subconjunto de la primera, cuando en realidad son dos conteos independientes de un escaneo en vivo del log — renombradas a "Últimas líneas analizadas" / "Coinciden con el filtro".
- **Auditoría solo reconocía 5 de 10 entidades y 4 de 12 acciones reales del backend**: el resto se mostraba con su nombre técnico en crudo (`ldap_user`, `login`, etc.) y no se podía filtrar por ellas. Completado el mapeo de etiquetas y las opciones de los dos filtros.
- **Tarjetas de resumen de Auditoría poco precisas**: mostraban las 3 entidades con más filas sin distinguir eventos de sesión de cambios de configuración reales, lo que hacía subir "Delay Pool" o "Usuario LDAP" al top mientras "Administrador" (dominado por logins) quedaba afuera pese a ser la entidad más numerosa. Reemplazadas por cuatro métricas elegidas a propósito: total de eventos, inicios de sesión fallidos, cambios de configuración (excluyendo login/login_failed) y eliminaciones.

### Añadido
- **Exportación de logs en NDJSON y formato nativo de Squid**, además de CSV (`GET /api/logs/export?format=csv|ndjson|raw`). El formato nativo preserva la línea original del access.log sin modificar, para herramientas que la esperan tal cual (AWStats, SARG, módulos Squid de Splunk/ELK); NDJSON para ingesta genérica en un SIEM.
- **Reenvío opcional a syslog externo** (página nueva "Syslog externo", tabla `syslog_config`, migración `0005`): un hilo de fondo seguido al access.log en tiempo real, con host/puerto/protocolo (UDP o TCP) y formato (RFC 3164 o RFC 5424, contenido raw o NDJSON) configurables desde el panel. Apagado por defecto — no se manda nada hasta configurar un host y habilitarlo a propósito. Probado en vivo con receptores UDP y TCP reales y con tráfico real del proxy, extremo a extremo.
- `POST /api/syslog/test` prueba un destino sin necesidad de guardar ni activar el reenvío real antes.

---

## [0.7.0] - 2026-08-23

Prueba funcional completa de la plataforma contra el sistema en marcha (no solo revisión de código), corrección de los bugs reales que salieron a la luz, y primera ronda de mejoras visuales del Dashboard y de Usuarios.

### Corregido
- **Condición de carrera en la sesión (`iat`/`password_changed_at`)**: el JWT trunca `iat` a segundos enteros al codificarlo, pero `password_changed_at` conserva microsegundos. Un login en el mismo segundo que un cambio de contraseña podía comparar `iat < changed_at` por el redondeo y cerrar la sesión recién creada con un 401 falso. Corregido con un margen de 2 segundos en la comparación.
- **`[object Object]` al crear o editar un usuario**: los errores de validación de Pydantic (contraseña corta, campo faltante) llegan como una lista de objetos, no como texto; el cliente los pasaba directo a `new Error()`, que los convierte a esa cadena literal. Ahora se extrae un mensaje legible.
- **Botones de Usuarios sin ninguna señal de que estaban trabajando**: bloquear a alguien reinicia Squid para purgar credenciales (10-20s reales). Sin ningún indicador visual, invitaba a hacer clic de nuevo — lo que de hecho encadenó varias acciones reales sobre las mismas cuentas durante las pruebas. Cada botón ahora se deshabilita y cambia de texto mientras la acción está en curso, con un guardado síncrono (no `useState`) para que ni siquiera clics disparados en el mismo instante generen una segunda petición.
- **Usuarios LDAP sin fecha de creación**: el modelo la tenía, pero el schema de respuesta nunca la incluía — se mostraba como "Invalid Date".
- **`index.html` sin cabeceras de caché**: un despliegue nuevo podía quedar invisible detrás de una copia vieja en el navegador. Ahora `index.html` se revalida siempre y los archivos con hash de la build se cachean un año sin riesgo.

### Cambiado
- **"Forzar re-autenticación" se eliminó.** Verificado en vivo: purgar la caché de Squid no fuerza un re-login visible si la contraseña sigue siendo válida — el navegador la reenvía solo y Squid la vuelve a aceptar sin preguntar nada. El botón prometía algo que no podía cumplir, por un límite real de HTTP Basic Auth (ningún servidor puede borrar la caché de un navegador ajeno), no un bug de código. "Bloquear acceso" queda como la única acción que interrumpe a alguien de verdad.
- **Usuarios LDAP nuevos quedan habilitados por defecto** (antes: allow-list estricto, deshabilitados hasta que un admin los habilitaba uno por uno). Es un cambio de postura de seguridad deliberado, a pedido explícito: ahora es deny-list — hay que deshabilitar a mano a quien no deba navegar.
- **Filtro de sincronización LDAP, configurable** (`sync_filter`, migración `0004`): antes estaba fijo en el código al filtro de Active Directory (`objectCategory=person`, atributo exclusivo de AD); contra OpenLDAP o cualquier otro LDAPv3 no encontraba a nadie, sin ningún error. Selector de "Tipo de directorio" en el panel con valores de partida para Active Directory, OpenLDAP y LDAP genérico.

### Añadido
- **Sección Usuarios unificada**: usuarios locales y LDAP en una sola tabla, con buscador, filtro por origen y por estado, columna de grupos a los que pertenece cada uno, e insignia de origen (Local/LDAP).
- **Modal de contraseña**: generar una automática o establecer una propia, con botón de copiar (con reserva para cuando el panel se sirve por HTTP plano, donde la Clipboard API del navegador no funciona).
- **Dashboard**: sparklines de tendencia en las 4 tarjetas superiores, tarjeta "Sistema" con indicadores circulares, curva de tráfico con interpolación monótona (sin inventar picos ni caer por debajo de los datos reales), tarjeta de aciertos de caché, latencia de respuesta (excluyendo túneles CONNECT, donde ese campo del log mide la duración de la conexión, no la respuesta), usuarios con más peticiones denegadas (cruzado contra el estado real de la cuenta, para no confundirlo con "cuenta bloqueada"), aviso de cambios sin aplicar.
- Auditoría del habilitar/deshabilitar de un usuario LDAP (antes no dejaba rastro).

### Rendimiento
- **Dashboard, de 4-8 segundos a 20-70 ms.** `container.stats()` del SDK de Docker fuerza dos muestreos separados por un segundo para calcular el delta de CPU, y se llamaba dos veces por carga. Ahora se lee un único `docker exec` a los ficheros de cgroup, con una caché de 2 segundos.

---

## [0.6.0] - 2026-08-23

Auditoría de seguridad completa y rediseño visual. 93 ficheros modificados en 6 commits.

### Seguridad
- **Control de roles real**: el rol `viewer` no restringía ninguna operación de escritura — solo dos endpoints de backup lo comprobaban. Ahora todas las rutas que modifican algo requieren rol de escritura, y la gestión de administradores requiere superadmin.
- **Rate limiting robusto**: el límite de intentos de login se esquivaba rotando la cabecera `X-Forwarded-For`. Ahora esa cabecera solo se acepta desde un proxy de confianza, y hay un segundo límite por cuenta independiente de la IP de origen. El middleware devolvía 500 en vez de 429 al superar el límite; corregido.
- **CORS restringido**: de `allow_origins=["*"]` con credenciales a una lista explícita, vacía por defecto.
- **Puerto 8000 ya no se publica**: el frontend habla con el backend por la red interna de Docker. La documentación interactiva solo se expone con `DEBUG=true`.
- **Revocación de sesión al cambiar contraseña**: los tokens JWT emitidos antes de un cambio de contraseña dejan de aceptarse, aunque no hayan expirado.
- **Sin contraseña fija en el código**: el administrador inicial se genera con una contraseña aleatoria, visible una sola vez en el log, y se exige cambiarla en el primer acceso. Las cuentas nuevas creadas por un superadmin también.
- **passlib retirado** (sin mantenimiento desde 2020) en favor de bcrypt directo; el coste de los hashes del proxy sube de 5 a 12 (configurable).
- El instalador deja de recomendar `curl | bash` y de imprimir credenciales en la salida.

### Squid y generación de configuración
- **SSL Bump operativo**: la base de certificados dinámicos vivía en `/tmp`, propiedad de `root`, y el proceso de Squid (usuario `proxy`) no podía escribir su índice — 595 errores y el generador de certificados muerto 41 veces. Ahora vive en el volumen persistente `squid-crtd`, con el propietario correcto.
- **Validación real antes de aplicar**: `squid -k parse` se ejecutaba en el contenedor del backend, donde no existe el binario, así que cualquier configuración se daba por válida. Ahora se valida dentro del contenedor de Squid y solo se escribe si es correcta.
- **Bloqueo HTTPS por SNI corregido**: no se generaba nada cuando una regla combinaba más de una condición.
- **Orden de las reglas respetado**: las reglas de denegación por grupo se refundían al final del fichero generado, independientemente del orden mostrado en el panel.
- Nueva exclusión de dominios del descifrado de SSL Bump (`ssl_bump_exclude`), para banca, sanidad o apps con certificate pinning.
- Validación de nombres, tipos y valores de ACLs/grupos contra inyección de directivas.
- Páginas de error en español, rotación diaria de logs, `store.log` desactivado por defecto.
- El cambio de puerto ya no borra el contenedor antes de crear el nuevo: lo renombra y lo restaura si la creación falla.

### Integridad de datos
- **Migraciones con Alembic** en lugar de `create_all`, que nunca alteraba tablas existentes.
- Borrar o renombrar una ACL o un grupo en uso se bloquea, indicando qué regla lo referencia.
- Clave foránea con borrado en cascada para los miembros de un grupo.
- El backup ahora exporta e importa grupos y usuarios LDAP; antes se perdían al restaurar.
- La caducidad de los usuarios del proxy (`expires_at`) se aplica de verdad al generar el fichero de contraseñas.
- Deshabilitar un usuario purga la caché de credenciales de Squid de inmediato, en vez de esperar hasta dos horas.
- El importador de squid.conf reconoce los parámetros de `auth_param` y ya no descarta ACLs declaradas en varias líneas.
- Auditoría ampliada a la gestión de administradores y al reordenado de reglas.

### Rendimiento
- El access.log se lee desde el final en bloques, con un tope de líneas examinadas, en vez de cargarse entero en memoria en cada consulta del visor y del dashboard.

### Interfaz
- Tema visual nuevo con la identidad del logo: paleta derivada del calamar, tipografía Figtree + JetBrains Mono, 46 iconos de línea propios que sustituyen a los emojis del menú.
- Menú agrupado en Vigilancia, Políticas y Sistema.
- Pantalla de cambio de contraseña, obligatoria en el primer acceso.
- Aviso visible cuando la cuenta conectada es de solo lectura.

---

## [0.5.0] - 2026-08-22

### Añadido
- **Autenticación combinada (local + LDAP)**: Helper personalizado (`squidmanager_auth_helper`)
  que consulta htpasswd local primero y luego LDAP. Resuelve la limitación de Squid de un
  único helper de auth básica.
- **Gestión de sesiones**: Botón "Forzar re-autenticación" (purga la caché de credenciales,
  global) y "Bloquear/Habilitar acceso" (bloqueo temporal por usuario).
- **Sincronización de usuarios LDAP**: Importa usuarios desde AD (`POST /api/ldap/sync`).
- **Allow-list estricto para LDAP**: Los usuarios LDAP no navegan por defecto; el admin los
  habilita individualmente en el panel.
- **Grupos de usuarios**: Crear grupos y asignar usuarios (locales o LDAP). Cada grupo genera
  una ACL `proxy_auth` en Squid para aplicar políticas por grupo.

### Corregido
- **Bug de auth dual**: Squid tenía dos líneas `auth_param basic program` (local + LDAP),
  lo que hacía que solo funcionara una. Resuelto con el helper combinado.
- **Test LDAP**: Reemplazado `ldapsearch`/`ldapwhoami` (no instalados) por la librería `ldap3`.
- **Atributo `dn` inválido** en la búsqueda LDAP.
- **Toast roto** en las páginas Notificaciones, Admins, Logs y Backup.

---

## [0.3.0] - 2026-08-22

### Añadido
- **SSL Bump completo**: Squid 6.12 compilado con OpenSSL + ssl-crtd
- **Bloqueo HTTPS por SNI**: Las ACLs `dstdomain` y `dstdom_regex` ahora bloquean tráfico HTTPS
- **Página de Certificado SSL**: Descarga de CA + instrucciones de instalación por SO
- **Delay Pools con interfaz visual**: Selector de clase, campos separados por nivel, unidades (KB/s, MB/s)
- **Página de LDAP**: Configuración + test de conexión con resultados paso a paso
- **Página de Auditoría**: Log de cambios con filtros y estadísticas
- **Notificaciones toast**: Feedback visual en todas las acciones (crear, editar, eliminar, aplicar)
- **Certificado CA descargable**: Endpoint `/api/squid/ca-cert`
- **Endpoint de estadísticas de auditoría**: `/api/audit/stats`
- **Detección automática de cambio de puerto**: Recrea el contenedor cuando `http_port` cambia
- **Regeneración de usuarios tras reinicio**: `squid_passwd` se regenera después de recrear el contenedor

### Corregido
- **passlib + bcrypt 5.x**: Fijada bcrypt==4.2.1 (incompatible con passlib)
- **Paquetes squid-ldap-auth**: No existen en Ubuntu 24.04, helpers incluidos en paquete squid
- **PID file stale**: Limpieza en entrypoint
- **Docker socket**: Montado en backend para controlar Squid via SDK
- **Formato htpasswd**: Squid basic_ncsa_auth requiere formato htpasswd, no bcrypt
- **Reorder de reglas**: Ruta `/reorder` movida antes de `/{rule_id}` en FastAPI
- **delay_access sin ACL**: Ahora usa `allow all` cuando no hay ACL específica
- **Entrypoint no pisa config del backend**: Solo escribe config temporal si no existe config generado

---

## [0.2.0] - 2026-08-22

### Añadido
- **Página de ACLs**: CRUD completo con 14 tipos soportados
- **Página de Reglas de Acceso**: CRUD con reorder ▲▼
- **Página de Configuración**: 12 parámetros editables por categoría
- **Botón "Aplicar Cambios" global**: En el sidebar con feedback visual
- **Dashboard mejorado**: Accesos directos a todas las páginas
- **13 ACLs de ejemplo**: Preconfiguradas (redes sociales, streaming, juegos, etc.)
- **8 reglas de ejemplo**: Preconfiguradas con orden correcto
- **Componente Toast reutilizable**: `useToast()` hook

### Corregido
- **Login no redirigía**: Fix en `main.tsx` para detectar token existente

---

## [0.1.0] - 2026-08-21

### Añadido
- **Panel web inicial**: React + Vite + TailwindCSS
- **Backend FastAPI**: 8 modelos, 5 routers, 3 servicios
- **Docker Compose**: 4 servicios (db, backend, squid, frontend)
- **Login con JWT**: Autenticación de admin
- **CRUD de usuarios del proxy**: Con autenticación básica (htpasswd)
- **Generador de squid.conf**: Template Jinja2 desde base de datos
- **Control de Squid via Docker SDK**: reconfigure, status
- **PostgreSQL 16**: Base de datos persistente
- **Squid en Docker**: Ubuntu 24.04 + Squid con delay pools
- **Instalación de Docker**: En servidor Ubuntu 24.04