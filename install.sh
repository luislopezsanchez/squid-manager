#!/bin/bash
# ============================================
# SquidManager - Script de instalación
# ============================================
# Despliega SquidManager desde cero en un servidor Ubuntu/Debian.
# Uso (descarga, revisa y ejecuta: no lo canalices directo a bash):
#   wget https://raw.githubusercontent.com/luislopezsanchez/squid-manager/main/install.sh
#   less install.sh          # revisa qué va a hacer en tu servidor
#   chmod +x install.sh
#   sudo ./install.sh
# ============================================

set -euo pipefail

# Defensivo, independiente de quien invoque este script: git (2.35.2+)
# aborta CUALQUIER operacion con "fatal: $HOME not set" si la variable esta
# directamente ausente del entorno (no alcanza con que este vacia), porque
# necesita ubicar el .gitconfig del usuario incluso para decidir si el
# repositorio es "de confianza". Mismo mecanismo, mismo riesgo, que en
# upgrade-nativo.sh/upgrade-docker.sh (ver sus comentarios). Se corre
# siempre como root (chequeo de mas abajo), asi que /root es el HOME
# correcto sin ninguna ambiguedad.
export HOME="${HOME:-/root}"

# Colores para output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

info()  { echo -e "${BLUE}[INFO]${NC} $1"; }
ok()    { echo -e "${GREEN}[OK]${NC} $1"; }
warn()  { echo -e "${YELLOW}[AVISO]${NC} $1"; }
fail()  { echo -e "${RED}[ERROR]${NC} $1"; exit 1; }

# ============================================
# 1. Verificar requisitos
# ============================================
info "Verificando requisitos del sistema..."

# Comprobar root
if [[ $EUID -ne 0 ]]; then
    fail "Este script debe ejecutarse como root (sudo ./install.sh)"
fi

# Comprobar SO
if [[ ! -f /etc/os-release ]]; then
    fail "Sistema operativo no soportado"
fi
source /etc/os-release
if [[ "$ID" != "ubuntu" && "$ID" != "debian" ]]; then
    warn "SO detectado: $PRETTY_NAME. Se recomienda Ubuntu/Debian. Continuando..."
fi

# Comprobar arquitectura
ARCH=$(uname -m)
if [[ "$ARCH" != "x86_64" && "$ARCH" != "aarch64" ]]; then
    fail "Arquitectura no soportada: $ARCH (se requiere x86_64 o aarch64)"
fi

# ============================================
# 2. Instalar Docker si no está
# ============================================
if ! command -v docker &>/dev/null; then
    info "Docker no encontrado. Instalando Docker Engine..."
    apt-get update
    apt-get install -y ca-certificates curl gnupg

    install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/$ID/gpg | gpg --dearmor -o /etc/apt/keyrings/docker.gpg
    chmod a+r /etc/apt/keyrings/docker.gpg

    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/$ID $(. /etc/os-release && echo $VERSION_CODENAME) stable" > /etc/apt/sources.list.d/docker.list

    apt-get update
    apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
    ok "Docker instalado correctamente"
else
    ok "Docker ya instalado: $(docker --version)"
fi

# Verificar Docker Compose
if ! docker compose version &>/dev/null; then
    fail "Docker Compose no disponible. Instala docker-compose-plugin"
fi
ok "Docker Compose: $(docker compose version)"

# ============================================
# 3. Obtener el código
# ============================================
# Dónde se instala.
#
# Si este script se está ejecutando desde dentro de un clon del repositorio, se
# usa ESE directorio. Antes la ruta estaba fija en /opt/squid-manager, así que
# quien clonaba en otro sitio y ejecutaba ./install.sh acababa con dos copias:
# el instalador descargaba una segunda a /opt y trabajaba allí, dejando el clon
# original sin usar y sin avisar de nada.
#
# Se puede forzar otra ruta con: INSTALL_DIR=/donde/sea ./install.sh
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ -n "${INSTALL_DIR:-}" ]]; then
    info "Ruta indicada por INSTALL_DIR: $INSTALL_DIR"
elif [[ -d "$SCRIPT_DIR/.git" && -f "$SCRIPT_DIR/docker-compose.yml" ]]; then
    INSTALL_DIR="$SCRIPT_DIR"
    info "Instalador ejecutado desde un clon: se usará $INSTALL_DIR"
else
    INSTALL_DIR="/opt/squid-manager"
fi

if [[ -d "$INSTALL_DIR/.git" ]]; then
    info "Actualizando SquidManager en $INSTALL_DIR..."
    cd "$INSTALL_DIR"
    # Un git pull sobre cambios locales los pisa sin avisar.
    if [[ -n "$(git status --porcelain)" ]]; then
        # El respaldo se deja junto al proyecto, no en /opt: con la ruta fija
        # acababa en un sitio que no tenía nada que ver con la instalación.
        BACKUP="${INSTALL_DIR%/}-backup-$(date +%Y%m%d-%H%M%S)"
        warn "Hay cambios locales sin confirmar. Copia de seguridad en $BACKUP"
        cp -a "$INSTALL_DIR" "$BACKUP"
        fail "Revisa tus cambios locales (git status) y vuelve a ejecutar el instalador."
    fi
    # La rama que el checkout ya tiene (no "main" a ciegas): re-ejecutar el instalador en una instalacion
    # que sigue otra rama la mezclaba con main.
    RAMA_ACTUAL="$(git branch --show-current 2>/dev/null || true)"
    git pull origin "${RAMA_ACTUAL:-main}"

    # El pull de arriba acaba de sobrescribir este mismo install.sh EN DISCO
    # si $0 es (o es una copia de) $INSTALL_DIR/install.sh -el caso tipico
    # de re-ejecutarlo sobre un clon existente para actualizar-. Bash ya
    # cargo en memoria la version VIEJA de todo lo que sigue (permisos,
    # .env, docker compose build/up), y seguiria con esa logica vieja
    # aunque los archivos ya cambiaron por debajo -mismo bug de fondo
    # encontrado y corregido en install-nativo.sh/upgrade-docker.sh (ver
    # sus comentarios). Se relanza como proceso nuevo para leer el
    # instalador ya actualizado. SQUIDMGR_INSTALL_REEXEC corta la
    # recursion: la segunda pasada repite este mismo pull (rapido y sin
    # efecto, ya esta al dia) pero no vuelve a relanzarse.
    if [[ -z "${SQUIDMGR_INSTALL_REEXEC:-}" ]]; then
        info "Continuando con el código ya actualizado (proceso nuevo)..."
        export SQUIDMGR_INSTALL_REEXEC=1
        export INSTALL_DIR
        exec bash "$INSTALL_DIR/install.sh"
    fi
else
    info "Clonando SquidManager a $INSTALL_DIR..."
    git clone https://github.com/luislopezsanchez/squid-manager.git "$INSTALL_DIR"
    cd "$INSTALL_DIR"
fi
ok "Código obtenido en $INSTALL_DIR"

# git 2.35.2+ se niega a operar sobre un repo cuyo dueño no es quien corre
# git ("detected dubious ownership"), y en Docker eso pasa siempre: el
# entrypoint del backend hace chown de este directorio al usuario sin
# privilegios (uid 999) en cada arranque, mientras que este script -y
# cualquier `git` que el admin ejecute luego a mano- corre como root.
# --system (no --global): dejarlo en /etc/gitconfig evita depender de HOME
# para ESTA operacion puntual -por mas que ya se defienda arriba, no vale
# la pena que dos mecanismos independientes tengan que funcionar bien para
# que esto no rompa-. Se declara confiable aquí, una vez, de forma
# idempotente.
git config --system --get-all safe.directory 2>/dev/null | grep -xF "$INSTALL_DIR" >/dev/null \
    || git config --system --add safe.directory "$INSTALL_DIR"

# ============================================
# 4. Configurar .env
# ============================================
if [[ ! -f ".env" ]]; then
    # Un .env nuevo trae una DB_PASS nueva, y eso choca con una base que ya
    # exista: PostgreSQL solo aplica POSTGRES_PASSWORD cuando crea la base
    # vacía, así que un volumen heredado de otra instalación conserva su
    # contraseña anterior y el backend no puede entrar. Como Compose nombra los
    # volúmenes por el directorio del proyecto, basta con reinstalar en otra
    # ruta con el mismo nombre de carpeta para tropezar con esto.
    PGDATA_VOL="$(basename "$INSTALL_DIR")_pgdata"
    if docker volume inspect "$PGDATA_VOL" &>/dev/null; then
        warn "Existe el volumen de base de datos '$PGDATA_VOL' de una instalación anterior,"
        warn "pero no hay un .env con su contraseña."
        echo
        echo "  Si genero una contraseña nueva, PostgreSQL seguirá esperando la anterior"
        echo "  y el backend no podrá arrancar. Elige una de las dos:"
        echo
        echo "  1) Empezar de cero. BORRA LOS DATOS de esa instalación:"
        echo "       docker volume rm $PGDATA_VOL"
        echo "     y vuelve a ejecutar el instalador."
        echo
        echo "  2) Conservar los datos: recupera el .env anterior (con su DB_PASS),"
        echo "     déjalo en $INSTALL_DIR y vuelve a ejecutar el instalador."
        echo
        fail "Instalación detenida para no dejar el sistema a medias."
    fi

    info "Creando archivo .env desde .env.example..."
    cp .env.example .env

    # Generar SECRET_KEY aleatoria
    SECRET_KEY=$(openssl rand -hex 32 2>/dev/null || head -c 64 /dev/urandom | tr -dc 'a-f0-9')
    sed -i "s|SECRET_KEY=.*|SECRET_KEY=$SECRET_KEY|" .env

    # Generar contraseña aleatoria para DB
    DB_PASS=$(openssl rand -hex 16 2>/dev/null || head -c 32 /dev/urandom | tr -dc 'a-f0-9')
    sed -i "s|DB_PASS=.*|DB_PASS=$DB_PASS|" .env

    # DATA_KEY: cifra en reposo las credenciales de terceros (LDAP, SMTP,
    # Telegram, IA, proxy padre, keytab). Deliberadamente una clave DISTINTA
    # de SECRET_KEY -ver la nota en .env.example.
    DATA_KEY=$(openssl rand -hex 32 2>/dev/null || head -c 64 /dev/urandom | tr -dc 'a-f0-9')
    sed -i "s|DATA_KEY=.*|DATA_KEY=$DATA_KEY|" .env

    ok ".env creado con SECRET_KEY, DATA_KEY y DB_PASS aleatorias"
else
    # Un .env que viene de una versión anterior puede traer la clave de
    # ejemplo, con la que cualquiera puede firmarse un token de admin.
    if grep -qE '^SECRET_KEY=(|change-me-in-production|changeme-in-production-please|dev-secret-key-change-in-production-2026)$' .env; then
        warn "El .env tiene una SECRET_KEY insegura. Generando una nueva..."
        NEW_KEY=$(openssl rand -hex 32)
        sed -i "s|^SECRET_KEY=.*|SECRET_KEY=$NEW_KEY|" .env
        warn "SECRET_KEY regenerada: las sesiones abiertas se cerrarán."
    fi
    if grep -qE '^DB_PASS=(|squidpass123)$' .env; then
        warn "El .env usa la contraseña de base de datos de ejemplo. Cámbiala manualmente:"
        warn "  1) edita DB_PASS en .env"
        warn "  2) ALTER USER squid WITH PASSWORD '...' en PostgreSQL"
        warn "  3) docker compose up -d"
    fi
    # DATA_KEY nunca se REGENERA si ya tiene un valor -a diferencia de
    # SECRET_KEY, hacerlo dejaria indescifrable cualquier credencial ya
    # cifrada con la clave anterior. Solo se agrega si falta del todo (un
    # .env de antes de que existiera esta variable) o esta vacia.
    if ! grep -qE '^DATA_KEY=' .env; then
        NEW_DATA_KEY=$(openssl rand -hex 32)
        printf '\n# Cifra en reposo las credenciales de terceros (ver .env.example)\nDATA_KEY=%s\n' "$NEW_DATA_KEY" >> .env
        ok "DATA_KEY agregada (instalación anterior a que existiera esta variable)."
    elif grep -qE '^DATA_KEY=$' .env; then
        NEW_DATA_KEY=$(openssl rand -hex 32)
        sed -i "s|^DATA_KEY=.*|DATA_KEY=$NEW_DATA_KEY|" .env
        ok "DATA_KEY generada."
    fi
    ok ".env ya existe. Manteniendo el resto de la configuración."
fi

# PROJECT_DIR tiene que apuntar siempre al sitio real del proyecto: el backend
# lo usa para recrear el contenedor de Squid con Compose cuando cambias el
# puerto desde el panel. Se reescribe en cada ejecución por si el proyecto se
# movió de directorio desde la instalación anterior.
if grep -qE '^PROJECT_DIR=' .env; then
    sed -i "s|^PROJECT_DIR=.*|PROJECT_DIR=$INSTALL_DIR|" .env
else
    printf '\n# Ruta absoluta del proyecto (la usa el backend para invocar Compose)\nPROJECT_DIR=%s\n' "$INSTALL_DIR" >> .env
fi

# El .env lleva SECRET_KEY (firma los JWT del panel) y DB_PASS en texto
# plano. Sin esto quedaba con los permisos por defecto de la umask del
# proceso -tipicamente 0644 con root-, legible por cualquier cuenta local
# sin privilegios: con la SECRET_KEY, cualquiera puede fabricarse un token
# de superadmin sin pasar por el login, y ni un cambio de contraseña del
# admin ni el limite de intentos lo detectan. El instalador nativo
# (install-nativo.sh) ya hacia esto desde el principio; era un olvido de
# este, no una decision (auditoria 2026-09-09, hallazgo 05-001). Se aplica
# siempre, tambien sobre un .env que ya existia de una instalacion previa
# sin este chmod.
chmod 600 .env
ok "Permisos de .env restringidos (600)"
ok "PROJECT_DIR apunta a $INSTALL_DIR"

# El backend corre en su contenedor como un usuario SIN privilegios (uid
# 999) y necesita leer $INSTALL_DIR/docker-compose.yml y $INSTALL_DIR/.env
# a través del bind-mount. Si algún directorio de la ruta no tiene permiso
# de acceso ("x") para "otros" -lo habitual si se clonó dentro de /root,
# que es 700- ese usuario no llega al fichero: el panel arranca, pero NO
# puede aplicar la configuración a Squid y el proxy se queda en el arranque
# provisional (solo localhost), sin un error que lo explique. Confirmado en
# vivo (una VM de pruebas, 2026-09-10). Se comprueba ANTES de levantar nada.
ruta_accesible_para_otros() {
    local d
    d="$(cd "$1" && pwd)"
    while :; do
        local perms
        perms="$(stat -c '%A' "$d" 2>/dev/null)" || return 1
        # 'drwxr-xr-x' -> el carácter 10 (índice 9) es la 'x' de "otros".
        [ "${perms:9:1}" = "x" ] || return 1
        [ "$d" = "/" ] && return 0
        d="$(dirname "$d")"
    done
}
if ! ruta_accesible_para_otros "$INSTALL_DIR"; then
    echo
    warn "La ruta de instalación no es accesible para el usuario del contenedor."
    echo
    echo "  $INSTALL_DIR está bajo un directorio sin permiso de acceso para"
    echo "  \"otros\" (típico: clonaste en /root, que es 700). El backend corre"
    echo "  como uid 999 dentro de su contenedor y no podrá leer"
    echo "  docker-compose.yml ni el .env a través del bind-mount."
    echo
    echo "  Efecto: el panel abre y se puede iniciar sesión, pero NO aplica la"
    echo "  configuración a Squid -el proxy se queda en el arranque provisional"
    echo "  (solo localhost)-."
    echo
    echo "  Solución recomendada: mové el proyecto a una ruta accesible, p. ej. /opt:"
    echo
    echo "      cd / && sudo mv \"$INSTALL_DIR\" /opt/squid-manager"
    echo "      cd /opt/squid-manager && sudo ./install.sh"
    echo
    echo "  Alternativa (mantener la ruta actual): dar permiso de TRAVERSÍA -no"
    echo "  de listado- al directorio que lo impide, p. ej.:  sudo chmod o+x /root"
    echo
    fail "Instalación detenida antes de levantar contenedores."
fi
ok "La ruta de instalación es accesible para el usuario del contenedor"

# ============================================
# 5. Desplegar contenedores
# ============================================
info "Desplegando contenedores (la primera vez compila Squid, ~10-15 min)..."
# En dos fases: primero todo salvo el servicio `updater` y despues este. Si solo falla construir el servicio de
# actualizacion (p. ej. un limite de descargas de Docker Hub), el resto del stack NO debe quedarse sin instalar.
# (Sin tuberias hacia `grep -q`: con `pipefail`, un grep que sale antes de tiempo da un falso negativo por SIGPIPE.)
_SERVICIOS="$(docker compose config --services 2>/dev/null || true)"
_PRINCIPALES=""
if grep -qx 'updater' <<< "$_SERVICIOS"; then
    _PRINCIPALES="$(grep -vx 'updater' <<< "$_SERVICIOS" | tr '\n' ' ')"
fi
# Sin servicio `updater` (compose antiguo) _PRINCIPALES queda vacio y esto es el `up -d --build` de siempre.
# shellcheck disable=SC2086
docker compose up -d --build $_PRINCIPALES
if [ -n "$_PRINCIPALES" ]; then
    docker compose up -d --build updater \
        || warn "No se pudo construir el servicio de actualizaciones (updater). Reintenta: docker compose up -d --build updater"
fi

ok "Contenedores desplegados"

# ============================================
# 6. Actualizaciones desde el panel
# ============================================
# Las aplica el servicio `updater` del propio stack (ver docker-compose.yml y updater/Dockerfile), que
# acaba de levantarse con el resto de contenedores: no depende de nada instalado en el host.
#
# Ademas se instala el temporizador de systemd del host como RESPALDO (mismo mecanismo que en
# instalacion nativa, ver install-nativo.sh y la nota de diseno en app/services/update_service.py): cede el
# turno mientras el servicio `updater` este vivo y toma el relevo si deja de estarlo. Como es un respaldo,
# un fallo aqui NO debe abortar la instalacion (antes `set -e` la cortaba en este punto, justo despues de
# levantar los contenedores, si faltaba /usr/local/lib/squidmanager: el instalador terminaba sin resumen).
info "Configurando las actualizaciones desde el panel..."
instalar_temporizador_host() {
    # El directorio solo lo creaba install-nativo.sh.
    install -d -o root -g root -m 755 /usr/local/lib/squidmanager || return 1
    install -o root -g root -m 755 "$INSTALL_DIR/docker-autoupdate-check.sh" \
        /usr/local/lib/squidmanager/docker-autoupdate-check.sh || return 1
    # Copia de upgrade-docker.sh propiedad de root: el temporizador ejecuta esa y no la del checkout.
    install -o root -g root -m 755 "$INSTALL_DIR/upgrade-docker.sh" \
        /usr/local/lib/squidmanager/upgrade-docker.sh || return 1
    install -o root -g root -m 755 "$INSTALL_DIR/backup-database.sh" \
        /usr/local/lib/squidmanager/backup-database.sh || return 1

    cat > /etc/systemd/system/squidmanager-docker-autoupdate.service <<EOF || return 1
[Unit]
Description=SquidManager (Docker) - Comprobar y aplicar actualizacion aprobada

[Service]
Type=oneshot
Environment=PROJECT_DIR=$INSTALL_DIR
ExecStart=/usr/local/lib/squidmanager/docker-autoupdate-check.sh
EOF

    cat > /etc/systemd/system/squidmanager-docker-autoupdate.timer <<'EOF' || return 1
[Unit]
Description=SquidManager (Docker) - Revisar actualizaciones pendientes cada minuto

[Timer]
OnBootSec=1min
OnUnitActiveSec=1min
AccuracySec=10s

[Install]
WantedBy=timers.target
EOF

    systemctl daemon-reload || return 1
    systemctl enable --now squidmanager-docker-autoupdate.timer >/dev/null 2>&1 || return 1
}
if instalar_temporizador_host; then
    ok "Temporizador de actualizaciones del host activo (respaldo, cada minuto)"
else
    warn "No se pudo instalar el temporizador de actualizaciones del host (es solo un respaldo)."
    warn "El servicio 'updater' del stack aplica las actualizaciones igualmente: docker compose ps updater"
fi
# Backup diario de la base de datos y purga mensual de la auditoria (auditoria 2026-12-24, OBS-2: antes dependian de
# un cron que el operador tenia que crear a mano). No se pisa un archivo que ya exista: puede estar editado.
if [ ! -e /etc/cron.d/squidmanager ] && [ -x /usr/local/lib/squidmanager/backup-database.sh ]; then
    cat > /etc/cron.d/squidmanager <<EOF
# SquidManager: copias y purga programadas por install.sh. Para cambiarlas, editar o borrar este archivo.
SHELL=/bin/bash
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
30 2 * * * root PROJECT_DIR=$INSTALL_DIR /usr/local/lib/squidmanager/backup-database.sh >> /var/log/squidmanager-backup.log 2>&1
0 3 1 * * root docker exec squidmgr-backend python -m scripts.purge_audit_log >> /var/log/squidmanager-purge.log 2>&1
EOF
    chmod 644 /etc/cron.d/squidmanager
    ok "Backup diario (02:30) y purga mensual de la auditoria programados en /etc/cron.d/squidmanager"
fi
_EN_MARCHA="$(docker compose ps --status running --services 2>/dev/null || true)"
if grep -qx 'updater' <<< "$_EN_MARCHA"; then
    ok "Servicio de actualizaciones (updater) en marcha"
else
    warn "El servicio de actualizaciones (updater) no esta en marcha todavia: docker compose logs updater"
fi

# ============================================
# 7. Esperar al backend y recoger la contraseña del admin
# ============================================
# La contraseña del administrador la genera el backend la primera vez que
# arranca, y solo la escribe una vez en su log. Se espera a que termine para
# poder mostrarla en el resumen: sin esta espera, el resumen remitía a un
# comando que todavía no devolvía nada, y no había forma de distinguir «aún no
# ha arrancado» de «ha fallado».
echo ""
info "Esperando a que el backend termine de arrancar..."

ADMIN_PASS=""
BACKEND_LISTO=""

for _ in $(seq 1 90); do
    LOG_BACKEND="$(docker compose logs backend 2>/dev/null || true)"

    if grep -q "Administrador inicial" <<< "$LOG_BACKEND"; then
        # El backend ya no la escribe en el log (auditoria 2026-12-24, SEC-3): deja la ruta de un archivo 600.
        _ARCHIVO_PASS="$(grep 'Administrador inicial' <<< "$LOG_BACKEND" | tail -1 \
            | sed -n 's/.*Contraseña inicial en: \([^ ]*\) .*/\1/p' | tr -d '\r')"
        if [[ -n "$_ARCHIVO_PASS" ]]; then
            ADMIN_PASS="$(docker exec squidmgr-backend cat "$_ARCHIVO_PASS" 2>/dev/null | tr -d '\r\n' || true)"
        else
            # Backend de una version anterior (la escribia en el log).
            ADMIN_PASS="$(grep -A3 'Administrador inicial' <<< "$LOG_BACKEND" \
                | grep 'Contrase' | tail -1 \
                | sed 's/.*Contrase[^:]*:[[:space:]]*//' | tr -d '\r')"
        fi
        BACKEND_LISTO="si"
        break
    fi

    # Arrancó bien pero sin crear administrador: ya existía de antes.
    if grep -q "Migraciones aplicadas" <<< "$LOG_BACKEND"; then
        BACKEND_LISTO="si"
        break
    fi

    if [[ "$(docker inspect squidmgr-backend --format '{{.State.Status}}' 2>/dev/null)" == "exited" ]]; then
        break
    fi

    sleep 2
done

# ============================================
# 8. Resumen
# ============================================
IP_SERVIDOR="$(hostname -I 2>/dev/null | awk '{print $1}')"
[[ -z "$IP_SERVIDOR" ]] && IP_SERVIDOR="localhost"
WEB_PORT_ACTUAL="$(grep -E '^WEB_PORT=' .env | cut -d= -f2 | tr -d ' \r')"
PROXY_PORT_ACTUAL="$(grep -E '^PROXY_PORT=' .env | cut -d= -f2 | tr -d ' \r')"

echo ""
info "Estado de los contenedores:"
docker compose ps

echo ""
if [[ -z "$BACKEND_LISTO" ]]; then
    warn "=========================================="
    warn "  El backend no llegó a arrancar"
    warn "=========================================="
    echo ""
    echo "  El resto de la instalación está hecha, pero el panel no funcionará"
    echo "  hasta resolverlo. Mira qué pasó con:"
    echo ""
    echo "      docker compose logs backend"
    echo ""
    exit 1
fi

ok "=========================================="
ok "  SquidManager instalado correctamente"
ok "=========================================="
echo ""
WEB_TLS_PORT_ACTUAL="$(grep -E '^WEB_TLS_PORT=' .env | cut -d= -f2 | tr -d ' \r')"
if [ -n "$WEB_TLS_PORT_ACTUAL" ]; then
    echo "  Panel web:   https://${IP_SERVIDOR}:${WEB_TLS_PORT_ACTUAL}  (certificado autofirmado: el navegador avisa la primera vez)"
else
    echo "  Panel web:   http://${IP_SERVIDOR}:${WEB_PORT_ACTUAL:-3000}"
fi
echo "  Proxy:       ${IP_SERVIDOR}:${PROXY_PORT_ACTUAL:-3128}"
echo ""
echo "  Acceso al panel:"
echo "    Usuario:     admin"
if [[ -n "$ADMIN_PASS" ]]; then
    echo "    Contraseña:  $ADMIN_PASS"
    echo ""
    echo "    Se te pedirá cambiarla al entrar. Queda en el historial de esta"
    echo "    terminal: bórralo si el equipo no es solo tuyo."
else
    echo "    El usuario admin ya existía de una instalación anterior:"
    echo "    entra con la contraseña que ya tenías."
fi
echo ""
echo "  Siguiente paso — para filtrar HTTPS:"
echo "    El proxy descifra el tráfico HTTPS con su propio certificado, así que"
echo "    hay que instalarlo en los equipos cliente:"
echo ""
echo "        Panel web → Certificado CA → descargar"
echo ""
echo "    Hay instaladores listos para Windows, macOS e iOS. Sin ese"
echo "    certificado, los sitios HTTPS fallarán en los clientes."
echo ""
