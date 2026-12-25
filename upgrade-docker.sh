#!/bin/bash
# Actualiza una instalacion Docker de SquidManager: backup previo de la
# base de datos, trae el codigo nuevo de forma segura, instala/actualiza el
# temporizador de actualizaciones del host, reconstruye y levanta los
# contenedores, reconstruye los indices de la base (necesario por el cambio
# de imagen de Postgres, ver el paso 5) y verifica que el panel responda al
# final.
#
# Se corre desde el directorio de la instalacion (no una ruta fija): usa el
# directorio donde vive ESTE script como PROJECT_DIR, salvo que se pase uno
# explicito por variable de entorno.
#
# Complementario a install-nativo.sh (que ya es seguro de re-ejecutar como
# forma de actualizar en modo nativo, ver docs/actualizacion.md): en Docker
# el equivalente documentado ya era corto (`git pull && docker compose up -d
# --build`), pero no incluia ni un backup previo ni la misma robustez ante
# cambios locales sin commitear -el mismo tipo de "git checkout aborta" que
# se encontro y corrigio para el instalador nativo puede pasar aca tambien,
# es el mismo mecanismo de git de por medio-.
set -euo pipefail

# Defensivo, independiente de quien invoque este script: git (2.35.2+)
# aborta CUALQUIER operacion con "fatal: $HOME not set" si la variable esta
# directamente ausente del entorno (no alcanza con que este vacia), porque
# necesita ubicar el .gitconfig del usuario incluso para decidir si el
# repositorio es "de confianza". Mismo mecanismo, mismo riesgo, que en
# upgrade-nativo.sh (ver su comentario): si el dia de mañana esto se lanza
# desde una unidad de systemd, un cron, o cualquier contexto que no sea un
# shell de login, HOME puede faltar sin que nadie se acuerde de pasarlo
# explicito. Fijarlo aca, sin pisar uno ya presente, hace que este script
# no dependa de que ESE detalle este bien resuelto en quien lo invoque. Se
# corre siempre como root (sudo, ver el resto del script), asi que /root es
# el HOME correcto sin ninguna ambiguedad.
export HOME="${HOME:-/root}"

PROJECT_DIR="${PROJECT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
cd "$PROJECT_DIR"
# Sin BRANCH explicito se sigue la rama que este checkout ya tiene (no "main" a ciegas): correr el
# script a mano en una instalacion que sigue otra rama la devolvia a main, con codigo viejo
# sobre una base de datos ya migrada.
BRANCH="${BRANCH:-$(git -C "$PROJECT_DIR" branch --show-current 2>/dev/null || true)}"
BRANCH="${BRANCH:-main}"

# Carga el .env SIN ejecutarlo: antes se hacia `. .env`, y en Docker ese fichero lo escribe el backend, asi que
# un backend comprometido podia meter ahi comandos que root ejecutaria al correr este script (cron, upgrade...).
# Solo se aceptan lineas CLAVE=VALOR, y el valor se toma tal cual (sin expansion ni sustitucion).
cargar_env_seguro() {
    local f="$1" linea clave valor
    [ -f "$f" ] || return 0
    while IFS= read -r linea || [ -n "$linea" ]; do
        [[ "$linea" =~ ^[[:space:]]*(export[[:space:]]+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$ ]] || continue
        clave="${BASH_REMATCH[2]}"; valor="${BASH_REMATCH[3]}"
        # Lista blanca: en Docker el .env lo puede escribir el backend, y una clave como BASH_ENV, PATH, LD_PRELOAD o
        # PROJECT_DIR le daria root a traves de este script (auditoria 2026-12-24, DEP-2).
        [[ "$clave" =~ ^(DB_USER|DB_NAME|DB_PASS|WEB_PORT|PROXY_PORT|DEPLOY_MODE|RETENCION_DIAS_BACKUP|HTTPS?_PROXY|NO_PROXY|https?_proxy|no_proxy)$ ]] || continue
        if [[ "$valor" =~ ^\"(.*)\"[[:space:]]*$ ]] || [[ "$valor" =~ ^\'(.*)\'[[:space:]]*$ ]]; then valor="${BASH_REMATCH[1]}"; fi
        export "$clave=$valor"
    done < "$f"
}

cargar_env_seguro "$PROJECT_DIR/.env"
WEB_PORT="${WEB_PORT:-3000}"

# Comprobacion de modo ANTES de tocar nada (backup, git reset): el path
# /opt/squid-manager es el default de LOS DOS modos, y los dos scripts se
# recomiendan en la doc, asi que correr el que no toca es un error facil.
# Sin este chequeo, el script hacia el backup y el `git reset --hard`
# -mutando el checkout- y recien moria en el paso 3 con un
# "docker: command not found" que no explica nada.
_MODO="$(printf '%s' "${DEPLOY_MODE:-}" | tr -d '[:space:]' | tr 'A-Z' 'a-z')"
if [ "$_MODO" = "native" ]; then
    echo "ERROR: el .env dice DEPLOY_MODE=native. Esta es una instalacion nativa" >&2
    echo "       (sin Docker). Usa upgrade-nativo.sh, no este script." >&2
    exit 1
fi
if ! command -v docker >/dev/null 2>&1; then
    echo "ERROR: no se encontro el comando 'docker'. Si esta es una instalacion" >&2
    echo "       nativa (sin Docker), usa upgrade-nativo.sh. Si es Docker, revisa" >&2
    echo "       que 'docker' este en el PATH del usuario que corre este script." >&2
    exit 1
fi
if ! docker compose version >/dev/null 2>&1; then
    echo "ERROR: 'docker compose' (plugin v2) no esta disponible. Este script lo" >&2
    echo "       necesita para reconstruir los contenedores." >&2
    exit 1
fi

# --- Blindaje contra corte de SSH ----------------------------------------
# El build de Squid tarda 10+ min. Corrido como `ssh host "bash
# upgrade-docker.sh"`, si la conexion se cae el script recibe SIGHUP y
# muere a mitad: git YA actualizado, imagenes a medio construir,
# contenedores SIN recrear -> el panel sigue sirviendo la version vieja (o
# un 502) y el codigo en disco queda por delante de lo que corre. Caso
# real, visto en un servidor de produccion y reproducido en una VM de
# prueba. Para evitarlo, el script se re-lanza desligado de la terminal
# (setsid, salida a un log) y esta primera invocacion sale enseguida
# diciendo como seguirlo. Opt-out: SQUIDMGR_UPGRADE_FOREGROUND=1 (util en
# tmux/screen o en consola local, donde no hay riesgo de corte).
if [ -z "${SQUIDMGR_UPGRADE_DETACHED:-}" ] && [ -z "${SQUIDMGR_UPGRADE_FOREGROUND:-}" ] \
        && command -v setsid >/dev/null 2>&1; then
    _LOG="$PROJECT_DIR/upgrade-docker-$(date +%Y%m%d_%H%M%S).log"
    echo "La actualizacion corre en SEGUNDO PLANO para sobrevivir a un corte de SSH."
    echo "  Log:    $_LOG"
    echo "  Seguir: tail -f \"$_LOG\""
    echo "  Al terminar, el log dice si quedo OK. Primer plano: SQUIDMGR_UPGRADE_FOREGROUND=1 sudo -E bash \"$0\""
    SQUIDMGR_UPGRADE_DETACHED=1 setsid bash "$0" "$@" >"$_LOG" 2>&1 </dev/null &
    echo "  PID:    $!"
    exit 0
fi
# ----------------------------------------------------------------------

# El directorio del proyecto vuelve a ser de root: versiones anteriores se lo daban al usuario del backend, que asi
# podia reemplazar los scripts que este proceso ejecuta como root (auditoria 2026-12-24, DEP-2). El backend solo
# conserva los archivos que escribe (ver backend/entrypoint.sh).
if [ "$(id -u)" = "0" ] && [ "$(stat -c %u "$PROJECT_DIR")" != "0" ]; then
    chown root:root "$PROJECT_DIR" && chmod 755 "$PROJECT_DIR"
fi
# El .env (SECRET_KEY, DB_PASS, DATA_KEY) tampoco es ya del backend (DEP-3): lo escribe solo el servicio de
# actualizacion, como root.
if [ "$(id -u)" = "0" ] && [ -f "$PROJECT_DIR/.env" ] && [ "$(stat -c %u "$PROJECT_DIR/.env")" != "0" ]; then
    chown root:root "$PROJECT_DIR/.env" && chmod 600 "$PROJECT_DIR/.env"
fi

# Desde SEC-2 el backend no arranca sin DATA_KEY: una instalacion anterior a esa variable la recibe aqui. Nunca se
# regenera si ya tiene valor (dejaria indescifrables las credenciales cifradas con la anterior).
if [ "$(id -u)" = "0" ] && [ -f "$PROJECT_DIR/.env" ] && ! grep -qE '^DATA_KEY=.+' "$PROJECT_DIR/.env"; then
    sed -i '/^DATA_KEY=$/d' "$PROJECT_DIR/.env"
    printf '\n# Cifra en reposo las credenciales de terceros (ver .env.example)\nDATA_KEY=%s\n' "$(openssl rand -hex 32)" >> "$PROJECT_DIR/.env"
    echo "DATA_KEY agregada al .env: guardala junto a las copias de la base."
fi

echo "=== 1. Backup antes de actualizar ==="
# Copia propiedad de root (imagen del updater o /usr/local/lib del host), nunca la del checkout.
SCRIPT_BACKUP=/usr/local/lib/squidmanager/backup-database.sh
[ -x "$SCRIPT_BACKUP" ] || SCRIPT_BACKUP="$PROJECT_DIR/backup-database.sh"
if [ -x "$SCRIPT_BACKUP" ]; then
    # Sin copia no se actualiza (auditoria 2026-12-24, DAT-4): si la migracion falla no habria a donde volver.
    PROJECT_DIR="$PROJECT_DIR" "$SCRIPT_BACKUP" || { echo "ERROR: el backup de la base fallo; no se actualiza. Revisa el motivo (espacio en disco, contenedor de la base) y vuelve a intentarlo." >&2; exit 1; }
else
    echo "AVISO: no se encontro backup-database.sh; se continua sin backup previo."
fi

echo
echo "=== 2. Trayendo el codigo nuevo (rama $BRANCH) ==="
# git 2.35.2+ se niega a operar sobre un repo cuyo dueno no es quien corre
# git ("detected dubious ownership"), y en Docker eso es LO NORMAL, no la
# excepcion: entrypoint.sh del backend le hace chown de este directorio al
# usuario sin privilegios (uid 999) en cada arranque, y este script se corre
# como root (sudo). Se declara el directorio como confiable antes de tocar
# nada. --system (no --global), igual que install-nativo.sh/install.sh:
# dejarlo en /etc/gitconfig evita depender de HOME para ESTA operacion
# puntual -por mas que ya se defienda arriba, no vale la pena que dos
# mecanismos independientes tengan que funcionar bien para que esto no
# rompa-. Idempotente: solo se agrega si no estaba.
git config --system --get-all safe.directory 2>/dev/null | grep -xF "$PROJECT_DIR" >/dev/null \
    || git config --system --add safe.directory "$PROJECT_DIR"

# Se descarta cualquier cambio local ANTES de cambiar de rama, no despues:
# `git checkout` se niega a cambiar de rama si eso pisaria una modificacion
# local (aunque el `reset --hard` de mas abajo la iba a descartar de todas
# formas), y sin este paso el script entero abortaria -mismo bug real
# encontrado y corregido en install-nativo.sh-. `git clean -fd` respeta
# .gitignore: no toca `.env`, `node_modules/` ni nada gitignored.
# Los hooks y el fsmonitor del repo los puede definir quien escriba en el checkout; root no los ejecuta.
g() { git -c core.hooksPath=/dev/null -c core.fsmonitor=false "$@"; }
g checkout --quiet -- . 2>/dev/null || true
g clean -fdq
g fetch --all --quiet

# BRANCH puede venir de una exportacion vieja en la shell del admin -de un
# intento anterior, de haber copiado un comando de otra instalacion, de un
# .bashrc con un "export BRANCH=..." que no se acordaba de tener- y el
# fallo de git para una rama que no existe ("couldn't find remote ref") no
# menciona en ningun lado que la causa es esa variable, ni cual es su
# valor: un admin sin ese contexto no tiene de donde partir. Bug real,
# visto en vivo: un usuario con BRANCH=despliegue-nativo exportado -una
# rama que nunca existio en este repositorio- se quedaba sin poder
# actualizar y sin ninguna pista de por que.
if ! git show-ref --verify --quiet "refs/remotes/origin/$BRANCH"; then
    echo "ERROR: la rama '$BRANCH' no existe en el repositorio remoto." >&2
    echo "       Ramas disponibles: $(git branch -r | grep -v -- '->' | sed 's#origin/##' | tr -d ' ' | tr '\n' ' ')" >&2
    echo "       Si no elegiste esta rama a proposito, probablemente quedo" >&2
    echo "       la variable BRANCH exportada de antes (revisa con 'echo \$BRANCH'" >&2
    echo "       y con 'unset BRANCH', o el .bashrc/.profile de este usuario)." >&2
    echo "       Para forzar la rama correcta: sudo BRANCH=main bash \"$0\"" >&2
    exit 1
fi

g checkout --quiet "$BRANCH"
# Auditoria 2026-12-24 (SUP-1): la actualizacion aprobada en el panel aplica EXACTAMENTE el commit que se
# ofrecio (TARGET_COMMIT), no lo que haya en la rama al momento de aplicar, y ese commit tiene que estar
# publicado en la rama. Sin TARGET_COMMIT (invocacion a mano) se sigue la punta de la rama, como siempre.
DESTINO="origin/$BRANCH"
if [ -n "${TARGET_COMMIT:-}" ]; then
    if ! [[ "$TARGET_COMMIT" =~ ^[0-9a-f]{40}$ ]] || ! g merge-base --is-ancestor "$TARGET_COMMIT" "origin/$BRANCH" 2>/dev/null; then
        echo "ERROR: el commit aprobado ($TARGET_COMMIT) no pertenece a origin/$BRANCH; no se actualiza." >&2; exit 1
    fi
    DESTINO="$TARGET_COMMIT"
fi
_ANTERIOR="$(g rev-parse HEAD)"
g reset --hard --quiet "$DESTINO"
echo "Codigo actualizado a $(git log --oneline -1)"
if [ "$_ANTERIOR" != "$(g rev-parse HEAD)" ]; then
    # Auditoria 2026-12-24 (DAT-4): para volver atras basta con el commit anterior (es antecesor de la rama) y la
    # copia de la base que se acaba de hacer.
    echo "$_ANTERIOR" > "$PROJECT_DIR/.commit_anterior"
    echo "Version anterior: $_ANTERIOR. Para volver: TARGET_COMMIT=$_ANTERIOR bash upgrade-docker.sh, y restore-database.sh con la copia de backups/."
fi

# El `git reset --hard` de arriba acaba de sobrescribir ESTE MISMO archivo en
# disco si el upgrade trae cambios en upgrade-docker.sh -exactamente lo que
# paso al probar 0.24.4 -> 73fbc04 en vivo (servidor de un usuario, 2026-09-13): el
# paso 5 de mas abajo seguia mostrando el mensaje y la logica de ANTES del
# pull (sin el reintento contra el backend, comprobando localhost:$WEB_PORT
# en vez de dentro del contenedor), aunque el checkout ya estuviera al dia -
# mismo bug de fondo que motivo separar install-nativo.sh de
# upgrade-nativo.sh (ver el comentario largo al principio de ese script):
# bash ya cargo el codigo VIEJO en memoria y sigue con el durante el resto de
# la corrida, aunque los archivos de disco -este script incluido- ya
# cambiaron por debajo. Se evita relanzando como proceso NUEVO, que si lee
# el archivo ya actualizado -nunca "source", para no heredar el bash viejo-.
# SQUIDMGR_UPGRADE_REEXEC corta la recursion: la segunda pasada repite el
# backup y el pull (rapido y sin efecto porque ya estan al dia) pero no
# vuelve a relanzarse.
if [ -z "${SQUIDMGR_UPGRADE_REEXEC:-}" ]; then
    echo
    echo "Continuando con el codigo ya actualizado (proceso nuevo)..."
    SQUIDMGR_UPGRADE_REEXEC=1 exec bash "$PROJECT_DIR/upgrade-docker.sh"
fi

echo
echo "=== 3. Configurando el temporizador de actualizaciones ==="
# Idempotente y barato: instalaciones de ANTES de que este mecanismo
# existiera (ver docs/project-log.md, "Actualizar instalaciones Docker
# desde el propio panel") lo reciben en la primera actualización manual que
# corran con el script nuevo, sin tener que volver a correr install.sh a
# mano. Mismo criterio que install.sh: sobrescribir las mismas unidades con
# el mismo contenido no rompe nada si ya estaban.
if [ -n "${SQUIDMGR_IN_UPDATER:-}" ] && [ "${SQUIDMGR_IN_UPDATER}" != "0" ]; then
    # Corre dentro del servicio `updater` del stack (ver updater/Dockerfile): no hay systemd del host
    # aqui, y el propio servicio es el que aplica las actualizaciones. Un temporizador del host que ya
    # existiera sigue funcionando como respaldo y cede el turno mientras el servicio este vivo.
    echo "OK: la actualizacion la aplica el servicio 'updater' del stack (no hace falta tocar el temporizador del host)."
elif [ "$(id -u)" = "0" ]; then
    # El directorio solo lo creaba install-nativo.sh: en un servidor que nunca tuvo una instalacion nativa los
    # `install` de abajo fallaban en silencio (antes llevaban `2>/dev/null || true`) y se creaba un temporizador
    # que apuntaba a un script inexistente. Ahora se crea, y un fallo se avisa en vez de ocultarse.
    install -d -o root -g root -m 755 /usr/local/lib/squidmanager \
        || echo "AVISO: no se pudo crear /usr/local/lib/squidmanager; el temporizador de actualizaciones no va a funcionar."
    install -o root -g root -m 755 "$PROJECT_DIR/docker-autoupdate-check.sh" \
        /usr/local/lib/squidmanager/docker-autoupdate-check.sh \
        || echo "AVISO: no se pudo instalar docker-autoupdate-check.sh; el temporizador de actualizaciones no va a funcionar."
    # Copia de ESTE script propiedad de root: el temporizador (root) ejecuta esa copia y no la del checkout,
    # que en Docker tiene un directorio del que es dueño el usuario del backend.
    install -o root -g root -m 755 "$PROJECT_DIR/upgrade-docker.sh" \
        /usr/local/lib/squidmanager/upgrade-docker.sh \
        || echo "AVISO: no se pudo instalar la copia de upgrade-docker.sh del temporizador."
    install -o root -g root -m 755 "$PROJECT_DIR/backup-database.sh" \
        /usr/local/lib/squidmanager/backup-database.sh \
        || echo "AVISO: no se pudo instalar la copia de backup-database.sh del temporizador."

    cat > /etc/systemd/system/squidmanager-docker-autoupdate.service <<EOF
[Unit]
Description=SquidManager (Docker) - Comprobar y aplicar actualizacion aprobada

[Service]
Type=oneshot
Environment=PROJECT_DIR=$PROJECT_DIR
ExecStart=/usr/local/lib/squidmanager/docker-autoupdate-check.sh
EOF

    cat > /etc/systemd/system/squidmanager-docker-autoupdate.timer <<'EOF'
[Unit]
Description=SquidManager (Docker) - Revisar actualizaciones pendientes cada minuto

[Timer]
OnBootSec=1min
OnUnitActiveSec=1min
AccuracySec=10s

[Install]
WantedBy=timers.target
EOF

    systemctl daemon-reload 2>/dev/null || true
    systemctl enable --now squidmanager-docker-autoupdate.timer >/dev/null 2>&1 \
        && echo "OK: temporizador de actualizaciones activo (cada minuto)." \
        || echo "AVISO: no se pudo activar el temporizador de actualizaciones (systemd no disponible aca?)."
else
    echo "AVISO: no se corre como root, se omite instalar/actualizar el temporizador de actualizaciones."
fi

echo
echo "=== 4. Reconstruyendo y levantando los contenedores ==="
# --build no es opcional: sin el, Docker reutiliza las imagenes que ya
# tiene y el codigo nuevo no llega a ejecutarse aunque el git de arriba
# haya ido bien.
# En dos fases: primero todo salvo el servicio `updater`, y despues este. Un fallo al construir el
# servicio de actualizacion (red caida, Docker Hub, etc.) no debe impedir actualizar el panel ni el
# proxy, y como el `updater` se recrea a si mismo, va el ultimo. Si no se pueden listar los servicios
# (compose antiguo) se hace como siempre: todo junto.
_SERVICIOS="$(docker compose config --services 2>/dev/null || true)"
if grep -qx 'updater' <<< "$_SERVICIOS"; then   # sin tuberias hacia `grep -q`: con pipefail daria un falso negativo por SIGPIPE
    _PRINCIPALES="$(grep -vx 'updater' <<< "$_SERVICIOS" | tr '\n' ' ')"
    # shellcheck disable=SC2086
    docker compose up -d --build $_PRINCIPALES
    if ! docker compose up -d --build updater; then
        echo "AVISO: no se pudo construir/levantar el servicio de actualizacion (updater)."
        echo "       El panel y el proxy SI se actualizaron. Reintenta: docker compose up -d --build updater"
    fi
else
    docker compose up -d --build
fi

echo
echo "=== 5. Reconstruyendo los indices de la base ==="
# Hasta 0.21.0 la imagen de Postgres era postgres:16-alpine (musl); desde
# 0.22.0 es pgvector/pgvector:pg16 (glibc). musl NO registra version de
# collation, asi que al cambiar de imagen Postgres NO avisa de nada -no hay
# version previa que comparar-, pero el ORDEN con el que compara texto SI
# cambia: los indices btree de columnas de texto (entre ellos el UNIQUE de
# proxy_users.username) quedan fisicamente ordenados con el criterio viejo
# y son logicamente corruptos -un lookup por indice puede no encontrar una
# fila, el UNIQUE puede dejar pasar un duplicado-. REINDEX los reconstruye
# con el criterio actual. Es rapido (los indices de este esquema son
# chicos) e idempotente: en una instalacion que no lo necesita -una nueva
# creada ya con locale C.UTF-8, o una ya reindexada- es un no-op barato. No
# es fatal si falla: se avisa como hacerlo a mano.
DB_USER="${DB_USER:-squid}"
DB_NAME="${DB_NAME:-squidmanager}"
_db_lista=0
for _ in $(seq 1 30); do
    if docker compose exec -T db pg_isready -U "$DB_USER" >/dev/null 2>&1; then
        _db_lista=1
        break
    fi
    sleep 2
done
if [ "$_db_lista" = "1" ] && docker compose exec -T db \
        psql -U "$DB_USER" -d "$DB_NAME" -v ON_ERROR_STOP=1 -qc "REINDEX DATABASE \"$DB_NAME\";" >/dev/null 2>&1; then
    echo "OK: indices reconstruidos."
else
    echo "AVISO: no se pudieron reconstruir los indices automaticamente. Hazlo a mano:"
    echo "  docker compose exec -T db psql -U $DB_USER -d $DB_NAME -c 'REINDEX DATABASE \"$DB_NAME\";'"
fi

echo
echo "=== 6. Verificando ==="
# Se comprueba el backend DESDE DENTRO del contenedor, no en
# localhost:$WEB_PORT del host: ese puerto puede estar detras de un proxy
# inverso (aaPanel, nginx del host) o incluso ocupado por otro servicio
# -visto en un servidor real donde :3000 era Grafana-, y ademas /health
# redirige a /login para peticiones que no vienen de localhost desde
# 0.24.x. Dentro del contenedor la respuesta es el JSON con la version.
_ESPERADO="$(git -C "$PROJECT_DIR" rev-parse --short HEAD 2>/dev/null || echo '')"
_HEALTH=""
for _ in $(seq 1 20); do
    _HEALTH="$(docker compose exec -T backend sh -c 'curl -fsS http://127.0.0.1:8000/health' 2>/dev/null || true)"
    [ -n "$_HEALTH" ] && break
    sleep 3
done

echo
if grep -qx 'updater' <<< "$_SERVICIOS"; then
    _EN_MARCHA="$(docker compose ps --status running --services 2>/dev/null || true)"
    if grep -qx 'updater' <<< "$_EN_MARCHA"; then
        echo "OK: el servicio de actualizacion (updater) esta en marcha."
    else
        echo "AVISO: el servicio de actualizacion (updater) no esta en marcha: docker compose logs updater"
    fi
fi
if [ -n "$_HEALTH" ]; then
    echo "OK: el backend responde -> $_HEALTH"
    echo
    echo "=================================================="
    echo " ACTUALIZACION COMPLETADA (rama $BRANCH, $_ESPERADO)"
    echo "=================================================="
    echo " El navegador puede seguir mostrando la version anterior por cache:"
    echo " forza recarga (Ctrl+Shift+R) y volve a iniciar sesion."
else
    echo "AVISO: el backend no respondio dentro del contenedor."
    echo "=================================================="
    echo " LA ACTUALIZACION NO TERMINO BIEN"
    echo "=================================================="
    echo " Revisa: docker compose logs backend"
    exit 1
fi
