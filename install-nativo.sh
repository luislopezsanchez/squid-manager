#!/bin/bash
# ============================================
# SquidManager - Instalacion nativa (sin Docker)
# ============================================
# Despliega SquidManager directamente sobre Ubuntu/Debian, con Squid, el panel
# y PostgreSQL corriendo como servicios del sistema.
#
# Uso (descarga, revisa y ejecuta: no lo canalices directo a bash):
#   wget https://raw.githubusercontent.com/luislopezsanchez/squid-manager/main/install-nativo.sh
#   less install-nativo.sh    # revisa que va a hacer en tu servidor
#   chmod +x install-nativo.sh
#   sudo ./install-nativo.sh
#
# Variables opcionales:
#   BRANCH=main WEB_PORT=3000 PROXY_PORT=3128 sudo -E ./install-nativo.sh
# ============================================

set -euo pipefail

# Proxy corporativo: si install-tras-proxy.sh --nativo dejo /etc/squidmanager/proxy.env, se lee
# como DATOS (no se ejecuta) y se exporta, para que apt, git, curl, pip y npm salgan por el proxy.
if [ -r /etc/squidmanager/proxy.env ]; then
    while IFS= read -r _linea_proxy || [ -n "$_linea_proxy" ]; do
        if [[ "$_linea_proxy" =~ ^(http_proxy|https_proxy|no_proxy|HTTP_PROXY|HTTPS_PROXY|NO_PROXY|NODE_EXTRA_CA_CERTS|PIP_CERT|REQUESTS_CA_BUNDLE|SSL_CERT_FILE|CURL_CA_BUNDLE)=(.*)$ ]]; then
            export "${BASH_REMATCH[1]}=${BASH_REMATCH[2]}"
        fi
    done < /etc/squidmanager/proxy.env
fi

# Si el usuario exporto el proxy a mano (sudo -E ./install-nativo.sh, el camino de la guia cuando solo se
# descarga este script) y todavia no hay fichero guardado, se guarda: el panel y las actualizaciones
# programadas correran sin esas variables y tambien necesitan salir por el proxy.
_PROXY_ENTORNO="${https_proxy:-${HTTPS_PROXY:-${http_proxy:-${HTTP_PROXY:-}}}}"
if [ -n "$_PROXY_ENTORNO" ] && [ ! -f /etc/squidmanager/proxy.env ] && [ "$(id -u)" -eq 0 ]; then
    _SIN_PROXY="${no_proxy:-${NO_PROXY:-}}"
    case ",$_SIN_PROXY," in *,localhost,*) ;; *) _SIN_PROXY="localhost,127.0.0.1,::1${_SIN_PROXY:+,$_SIN_PROXY}" ;; esac
    mkdir -p /etc/squidmanager
    ( umask 077
      printf '%s\n' "http_proxy=$_PROXY_ENTORNO" "https_proxy=$_PROXY_ENTORNO" "no_proxy=$_SIN_PROXY" \
                     "HTTP_PROXY=$_PROXY_ENTORNO" "HTTPS_PROXY=$_PROXY_ENTORNO" "NO_PROXY=$_SIN_PROXY" > /etc/squidmanager/proxy.env )
    export no_proxy="$_SIN_PROXY" NO_PROXY="$_SIN_PROXY"
    echo "[INFO] Proxy detectado en el entorno: guardado en /etc/squidmanager/proxy.env (solo root) para el panel y las actualizaciones."
fi

# Colores para output
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; BLUE='\033[0;34m'; NC='\033[0m'

info()  { echo -e "${BLUE}[INFO]${NC} $1"; }
ok()    { echo -e "${GREEN}[OK]${NC} $1"; }
warn()  { echo -e "${YELLOW}[AVISO]${NC} $1"; }
fail()  { echo -e "${RED}[ERROR]${NC} $1"; exit 1; }
paso()  { echo; echo -e "${BLUE}=== $1 ===${NC}"; }

# ============================================
# Parametros
# ============================================
REPO_URL="${REPO_URL:-https://github.com/luislopezsanchez/squid-manager.git}"
BRANCH="${BRANCH:-main}"
INSTALL_DIR="${INSTALL_DIR:-/opt/squid-manager}"
APP_USER="${APP_USER:-squidmgr}"

# Si ya hay un .env de una instalacion anterior, sus valores tienen prioridad
# sobre los valores por defecto de mas abajo -pero NUNCA sobre una variable
# que quien invoca el script ya haya exportado a proposito (BRANCH=pruebas
# sudo -E ./install-nativo.sh sigue funcionando igual)-.
#
# Sin esto, volver a correr este script -que es exactamente lo que
# docs/actualizacion.md recomienda como forma de actualizar una instalacion
# nativa, porque de paso repara sudoers/systemd/cron/pgvector si algo de eso
# quedo desactualizado- reescribia el .env entero con valores de fabrica en
# cada corrida: rotaba el SECRET_KEY (cerraba la sesion de todo el mundo sin
# aviso) y podia perder un CORS_ORIGINS o un WEB_PORT personalizados. Bug
# real, encontrado probando el upgrade en vivo antes de recomendar este
# camino como "el" procedimiento de actualizacion.
_ENV_PREVIO="$INSTALL_DIR/.env"
_REINSTALACION=0; [ -f "$_ENV_PREVIO" ] && _REINSTALACION=1
if [ -f "$_ENV_PREVIO" ]; then
    for _VAR in SECRET_KEY DATA_KEY WEB_PORT WEB_TLS_PORT WEB_HTTP_REDIRECT CORS_ORIGINS TRUSTED_PROXY_HOSTS DEBUG BCRYPT_COST ACCESS_TOKEN_EXPIRE_MINUTES ADMIN_INITIAL_PASSWORD SALIENTES_DENEGADAS CATEGORIAS_PERMITIR_PRIVADAS; do
        if [ -z "${!_VAR:-}" ]; then
            # "|| true" en la asignacion misma, no solo en el uso de mas
            # abajo: con "set -o pipefail" activo, "grep (sin coincidencias)
            # | cut" devuelve fallo aunque cut si haya corrido bien -y esta
            # asignacion NO esta protegida por ningun "if"/"||", asi que con
            # "set -e" abortaba el script COMPLETO ahi mismo, en silencio,
            # ni bien tocaba una variable ausente del .env previo. Eso es
            # EXACTAMENTE lo que pasa con DATA_KEY en cualquier instalacion
            # de antes de que existiera esa variable -o sea, cualquier
            # instalacion existente hoy-. Bug real y grave, encontrado
            # corriendo el upgrade de verdad sobre una instalacion con datos
            # reales (una VM de pruebas, 2026-09-09): el script moria justo
            # despues del backup, sin imprimir un solo error.
            _VALOR="$(grep -m1 "^${_VAR}=" "$_ENV_PREVIO" 2>/dev/null | cut -d= -f2-)" || true
            [ -n "$_VALOR" ] && export "$_VAR=$_VALOR" || true
        fi
    done
    # DB_PASS no se guarda como linea propia: vive embebida en DATABASE_URL
    # (postgresql+psycopg://usuario:CONTRASEÑA@host/base). Se extrae de ahi
    # para no rotarla en cada actualizacion sin necesidad -aunque rotarla
    # tampoco rompe nada por si sola (el ALTER ROLE de mas abajo usa el mismo
    # valor nuevo), es churn de un secreto sin motivo real.
    if [ -z "${DB_PASS:-}" ]; then
        # "|| true" tambien en la asignacion: mismo motivo de pipefail que
        # arriba (grep sin match + sed => la asignacion entera falla y
        # aborta el script bajo set -e), aunque en la practica DATABASE_URL
        # siempre existe en un .env previo real.
        _DB_PASS_PREVIA="$(grep -m1 '^DATABASE_URL=' "$_ENV_PREVIO" 2>/dev/null | sed -E 's#.*://[^:]+:([^@]+)@.*#\1#')" || true
        # Mismo motivo del "|| true" de arriba: sin esto, un .env previo sin
        # DATABASE_URL (no debería pasar, pero defensivo es gratis) abortaria
        # el script entero en silencio en vez de seguir y generar una nueva.
        [ -n "$_DB_PASS_PREVIA" ] && export "DB_PASS=$_DB_PASS_PREVIA" || true
    fi
fi

WEB_PORT="${WEB_PORT:-3000}"
# Panel por HTTPS (auditoria 2026-12-24, DEP-4). Una instalacion nueva redirige el HTTP a HTTPS; una que ya
# existia sin esta clave en su .env sigue sirviendo por HTTP como hasta ahora (no cambia nada sin pedirlo).
WEB_TLS_PORT="${WEB_TLS_PORT:-3443}"
if [ -z "${WEB_HTTP_REDIRECT:-}" ]; then
    if [ -f "$INSTALL_DIR/.env" ]; then WEB_HTTP_REDIRECT=0; else WEB_HTTP_REDIRECT=1; fi
fi
PROXY_PORT="${PROXY_PORT:-3128}"
DB_NAME="${DB_NAME:-squidmanager}"
DB_USER="${DB_USER:-squid}"
API_PORT="${API_PORT:-8000}"

SQUID_BIN="/usr/sbin/squid"
CERTGEN="/usr/lib/squid/security_file_certgen"
CA_DIR="/etc/squid/ssl_cert"
CRTD_DIR="/var/lib/ssl_crtd/db"

# ============================================
# 1. Requisitos
# ============================================
paso "1. Comprobando requisitos"

[ "$(id -u)" -eq 0 ] || fail "Ejecuta este script como root (sudo)."

[ -f /etc/os-release ] || fail "No se pudo identificar el sistema operativo."
. /etc/os-release
case "${ID:-}${ID_LIKE:-}" in
    *debian*|*ubuntu*) ok "Sistema: ${PRETTY_NAME}" ;;
    *) fail "Solo se admite Debian/Ubuntu. Detectado: ${PRETTY_NAME:-desconocido}" ;;
esac

[ "$(uname -m)" = "x86_64" ] || warn "Arquitectura $(uname -m): no probada, se continua."

if command -v docker >/dev/null 2>&1 && docker ps --format '{{.Names}}' 2>/dev/null | grep '^squidmgr-' >/dev/null; then
    fail "Hay contenedores de SquidManager corriendo. Esta instalacion es la alternativa a Docker, no un complemento: parala antes con 'docker compose down'."
fi

# ============================================
# 2. Paquetes del sistema
# ============================================
paso "2. Instalando paquetes"

export DEBIAN_FRONTEND=noninteractive
# needrestart reinicia systemd-resolved en cuanto termina el apt, y el clon
# del paso 4 se queda sin DNS ("Could not resolve host: github.com").
# Suspenderlo aqui no deja nada a medias: los servicios que instalamos se
# arrancan explicitamente en el paso 10.
export NEEDRESTART_MODE=a
export NEEDRESTART_SUSPEND=1
apt-get update -qq

# squid-openssl, NO squid: el paquete 'squid' a secas es la variante GnuTLS,
# que no trae SSL bump ni el generador de certificados. Se comprueba mas abajo.
PAQUETES=(
    squid-openssl squid-langpack
    postgresql
    python3 python3-venv python3-pip python3-bcrypt python3-ldap3
    nginx
    # nodejs/npm NO van aca a proposito -ver por que justo debajo del
    # apt-get install de este array, junto al chequeo de version de Node.
    # apache2-utils trae htpasswd, que es con lo que el panel genera el hash de
    # cada usuario del proxy. Sin el, crear un usuario falla y el mensaje ni
    # siquiera tiene sentido en esta instalacion ("reconstruye la imagen").
    apache2-utils
    # libarchive-tools trae bsdtar: lo usa Backup y migracion para leer un .rar / .7z
    # con el directorio del Squid de origen (licencia libre, sin unrar).
    libarchive-tools
    openssl ca-certificates logrotate cron git curl
    # sudo: lo usa el propio script mas abajo (crear la base como el usuario
    # postgres, "visudo -cf" al final) y, en tiempo de ejecucion, el backend
    # (squidmgr necesita "sudo -n" para las 4 acciones con privilegio -ver
    # runtime/native_runtime.py-). Las imagenes de Ubuntu Server lo traen de
    # fabrica, pero un Debian minimo/netinstall NO -bug real, encontrado
    # instalando en un Debian 12 limpio (una VM de pruebas, 2026-09-09): el script
    # fallaba en "sudo: command not found" en el primer uso, mucho antes de
    # llegar a la parte que de verdad necesita privilegios-.
    sudo
    # gnupg: hace falta para importar la clave del repositorio PGDG mas abajo
    # (gpg --dearmor), solo relevante en Debian pero barato de tener siempre.
    gnupg
    # conntrack: para poder terminar la conexion ya abierta de un cliente
    # (ver runtime/native_runtime.py:disconnect_client) -no es algo que
    # Squid pueda hacer por si solo, opera sobre la tabla de conexiones del
    # kernel, y ese comando no viene instalado por defecto.
    conntrack
)
info "Paquetes: ${PAQUETES[*]}"
apt-get install -y -qq "${PAQUETES[@]}" >/dev/null || fail "No se pudieron instalar los paquetes."

# pgvector: el paquete es especifico de la version mayor de Postgres
# (postgresql-16-pgvector, postgresql-17-pgvector...), asi que se instala
# aparte una vez que ya sabemos cual quedo instalada. Lo usa el asistente de
# IA para buscar en la documentacion por significado, no solo por palabra
# exacta -sin esto la extension no existe y esa funcion no puede activarse-.
PG_MAJOR="$(sudo -u postgres psql -tAc 'SHOW server_version;' | cut -d. -f1 | tr -d '[:space:]')"

# En Debian, el paquete de pgvector NO esta en los repos propios de la
# distribucion -recien entro al archivo de Debian a partir de trixie
# (Debian 13); en bookworm (Debian 12) no existe bajo ningun nombre-, asi
# que "apt-get install postgresql-${PG_MAJOR}-pgvector" siempre falla ahi
# con "Unable to locate package", aunque el resto de la instalacion haya
# ido bien. Bug real reportado por un usuario en Debian 12: la doc promete
# soporte para Debian 12 (ver README) pero el script nunca agregaba el
# repositorio que ese paquete necesita en esa distro.
# En Ubuntu no hace falta nada de esto: postgresql-${PG_MAJOR}-pgvector ya
# esta en el repo "universe" de la propia distro (verificado en 22.04 y
# 24.04), asi que ahi no se toca ningun apt source.
if [ "${ID:-}" = "debian" ] && [ ! -f /etc/apt/sources.list.d/pgdg.list ]; then
    info "Debian no trae pgvector en sus propios repos; agregando el repositorio oficial de PostgreSQL (PGDG) solo para ese paquete."
    install -d /usr/share/keyrings
    curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc \
        | gpg --dearmor -o /usr/share/keyrings/postgresql.gpg \
        || fail "No se pudo importar la clave del repositorio de PostgreSQL (PGDG)."
    echo "deb [signed-by=/usr/share/keyrings/postgresql.gpg] https://apt.postgresql.org/pub/repos/apt ${VERSION_CODENAME}-pgdg main" \
        > /etc/apt/sources.list.d/pgdg.list

    # Sin esto, PGDG reemplaza silenciosamente el Postgres que ya trae
    # Debian: sus paquetes llevan un numero de version mayor (Postgres 18
    # hoy) y, con la prioridad por defecto, apt prefiere ESE en cualquier
    # instalacion futura de "postgresql" a secas -exactamente lo que hace
    # este mismo script en cada re-corrida (paso 2, PAQUETES)-. Bug real,
    # reproducido en una VM de pruebas: una segunda corrida de este script tras
    # la primera (con el repo PGDG ya agregado) instalo postgresql-18 al
    # lado del 15 que ya tenia los datos, y el cluster 15 quedo sin
    # servicio.
    #
    # El pineo tiene que ser especifico del metapaquete "postgresql", no
    # de todo el origen PGDG -bajar la prioridad de TODO el repo (como
    # sugiere la receta generica de wiki.postgresql.org/wiki/Apt) rompe la
    # instalacion de postgresql-15-pgvector: su propia dependencia
    # "postgresql-15" queda marcada como no instalable porque el resolver
    # de apt no puede reconciliar el pineo bajo con el paquete ya instalado
    # -reproducido tambien en una VM de pruebas, "E: Unable to correct problems,
    # you have held broken packages"-. Bloquear solo "postgresql" a secas
    # evita el salto de version mayor sin tocar nada mas: postgresql-15,
    # postgresql-client-15 y postgresql-15-pgvector siguen resolviendo
    # libremente contra PGDG -incluso pueden actualizarse ahi dentro de la
    # misma version mayor 15, que es seguro-, solo el metapaquete que no
    # fija version quedas atado a lo que trae Debian.
    cat > /etc/apt/preferences.d/pgdg.pref <<EOF
Package: postgresql
Pin: release o=apt.postgresql.org
Pin-Priority: -1
EOF

    apt-get update -qq
fi

apt-get install -y -qq "postgresql-${PG_MAJOR}-pgvector" >/dev/null \
    || fail "No se pudo instalar postgresql-${PG_MAJOR}-pgvector."
ok "Paquetes instalados"

# Squid tiene que estar compilado con OpenSSL o el SSL bump del panel no
# funcionara, y el fallo aparecera mucho mas tarde y sin relacion aparente.
OPCIONES="$($SQUID_BIN -v 2>&1 || true)"
echo "$OPCIONES" | grep -- "--with-openssl" >/dev/null || fail "El Squid instalado no tiene --with-openssl. Instala squid-openssl."
[ -x "$CERTGEN" ] || fail "Falta $CERTGEN: el paquete de Squid no trae el generador de certificados."
ok "Squid $($SQUID_BIN -v 2>&1 | head -1 | grep -oE '[0-9]+\.[0-9]+' | head -1) con SSL bump"

# Binarios que el backend ejecuta en tiempo de ejecucion. Se comprueban aqui a
# proposito: si falta alguno, es mejor que la instalacion se pare ahora que
# descubrirlo el dia que alguien intente crear un usuario y reciba un error que
# no dice nada util.
for BIN in htpasswd openssl; do
    command -v "$BIN" >/dev/null 2>&1 || fail "Falta el comando '$BIN', que el panel necesita en marcha."
done
ok "Herramientas del panel disponibles (htpasswd, openssl)"

# nodejs/npm quedaron fuera del PAQUETES de arriba a proposito: el nodejs
# de Ubuntu/Debian declara "Conflicts: npm" contra CUALQUIER nodejs que no
# venga de su propio repo -NodeSource, nvm, un tarball manual-, y al
# revés tambien. Metidos en el mismo lote atomico que todo lo demas, un
# Node ya instalado por otra via (aunque sea mas nuevo y perfectamente
# valido) tumbaba la instalacion ENTERA con "Unable to correct problems,
# you have held broken packages" -bug real, encontrado en un servidor con
# Node 22 de NodeSource ya instalado para otro servicio del mismo host
# (un servidor compartido de un usuario, 2026-09-13)-, sin llegar siquiera a este chequeo de
# version que ya sabia que ese Node de sobra alcanzaba.
NODE_MAJOR="$(node -v 2>/dev/null | sed 's/^v//' | cut -d. -f1 || echo 0)"
if [ "${NODE_MAJOR:-0}" -ge 18 ] && command -v npm >/dev/null 2>&1; then
    ok "Node $(node -v) ya instalado ($(command -v node)); se usa tal cual, sin tocar paquetes."
else
    # Intento normal por el repo de la distro -es lo que ya cubria el caso
    # comun (Ubuntu 24.04 trae Node 18.19 de fabrica)-, tolerando que
    # falle (por ejemplo, por el mismo tipo de conflicto de arriba con un
    # nodejs residual de otro origen que no llegaba a cumplir la version
    # minima) para caer al repositorio de NodeSource en vez de abortar.
    apt-get install -y -qq nodejs npm >/dev/null 2>&1 || true
    NODE_MAJOR="$(node -v 2>/dev/null | sed 's/^v//' | cut -d. -f1 || echo 0)"
    if [ "${NODE_MAJOR:-0}" -lt 18 ]; then
        warn "Node ${NODE_MAJOR:-ausente} es demasiado antiguo o no se pudo instalar desde el repo de la distro; instalando Node 20 desde NodeSource."
        # Sin "curl | bash" (auditoria 2026-12-24, DEP-6): se anade el repositorio a mano y solo si la clave
        # descargada es la de NodeSource (huella fijada aqui); apt verifica despues cada paquete con ella.
        _NS_HUELLA="6F71F525282841EEDAF851B42F59B5F99B1BE0B4"
        _NS_CLAVE="$(mktemp)"
        curl -fsSL https://deb.nodesource.com/gpgkey/nodesource-repo.gpg.key -o "$_NS_CLAVE" \
            || fail "No se pudo descargar la clave del repositorio de Node 20."
        gpg --show-keys --with-colons "$_NS_CLAVE" 2>/dev/null | grep "^fpr:::::::::${_NS_HUELLA}:" >/dev/null \
            || fail "La clave descargada de NodeSource no es la esperada (${_NS_HUELLA}): no se anade el repositorio."
        install -d -m 755 /usr/share/keyrings
        gpg --dearmor <"$_NS_CLAVE" >/usr/share/keyrings/nodesource.gpg && chmod 644 /usr/share/keyrings/nodesource.gpg
        rm -f "$_NS_CLAVE"
        echo "deb [signed-by=/usr/share/keyrings/nodesource.gpg] https://deb.nodesource.com/node_20.x nodistro main" \
            >/etc/apt/sources.list.d/nodesource.list
        apt-get update -qq >/dev/null 2>&1 || fail "No se pudo anadir el repositorio de Node 20."
        apt-get install -y -qq nodejs >/dev/null || fail "No se pudo instalar Node 20."
    fi
fi
ok "Node $(node -v)"

# ============================================
# 3. Usuarios
# ============================================
paso "3. Creando usuarios del sistema"

# 'proxy' viene de base-passwd, pero puede faltar si alguien lo borro.
getent group proxy >/dev/null || groupadd -r -g 13 proxy
id proxy >/dev/null 2>&1 || useradd -r -u 13 -g proxy -s /usr/sbin/nologin -d /nonexistent proxy
ok "Usuario proxy: uid=$(id -u proxy) gid=$(id -g proxy)"

# El panel corre con su propio usuario, cuyo grupo primario es 'proxy'. Asi
# puede escribir los ficheros que Squid necesita leer (htpasswd, LDAP) sin
# tener que hacer chown, que exigiria ser root.
if ! id "$APP_USER" >/dev/null 2>&1; then
    useradd -r -g proxy -s /usr/sbin/nologin -d "$INSTALL_DIR" "$APP_USER"
fi
ok "Usuario del panel: $APP_USER (grupo primario: $(id -gn "$APP_USER"))"

# ============================================
# 4. Codigo
# ============================================
paso "4. Obteniendo el codigo"

if [ -d "$INSTALL_DIR/.git" ]; then
    ES_ACTUALIZACION=1
    info "Ya existe un checkout en $INSTALL_DIR; actualizando a $BRANCH"
    # Se descarta cualquier cambio local ANTES de cambiar de rama, no
    # despues: `git checkout` se niega a cambiar de rama si eso pisaria una
    # modificacion local (aunque el reset --hard de abajo la iba a borrar
    # de todas formas), y aborta el script entero -bug real, encontrado
    # probando el upgrade en vivo: un `pip install`/`npm install` corrido a
    # mano deja el lockfile con una version resuelta distinta a la
    # commiteada, y sin este paso cualquier actualizacion posterior fallaba
    # con "Your local changes... would be overwritten by checkout". Un
    # script de actualizacion no puede depender de que el checkout este
    # impoluto: es exactamente lo que viene a resolver.
    git -C "$INSTALL_DIR" checkout --quiet -- . 2>/dev/null || true
    git -C "$INSTALL_DIR" clean -fdq
    git -C "$INSTALL_DIR" fetch --all --quiet

    # BRANCH puede venir de una exportacion vieja en la shell del admin -de
    # un intento anterior, de haber copiado un comando de otra instalacion,
    # de un .bashrc con un "export BRANCH=..." que no se acordaba de tener-
    # y el fallo de git para una rama que no existe ("couldn't find remote
    # ref") no menciona en ningun lado que la causa es esa variable, ni
    # cual es su valor. Mismo fix que upgrade-nativo.sh/upgrade-docker.sh.
    if ! git -C "$INSTALL_DIR" show-ref --verify --quiet "refs/remotes/origin/$BRANCH"; then
        RAMAS_DISPONIBLES="$(git -C "$INSTALL_DIR" branch -r | grep -v -- '->' | sed 's#origin/##' | tr -d ' ' | tr '\n' ' ')"
        fail "La rama '$BRANCH' no existe en el repositorio remoto. Ramas disponibles: $RAMAS_DISPONIBLES. Si no elegiste esta rama a proposito, probablemente quedo la variable BRANCH exportada de antes (revisa con 'echo \$BRANCH' y con 'unset BRANCH', o el .bashrc/.profile de este usuario). Para forzar la rama correcta: sudo BRANCH=main bash install-nativo.sh"
    fi

    git -C "$INSTALL_DIR" checkout --quiet "$BRANCH"
    # Auditoria 2026-12-24 (SUP-1): la actualizacion aprobada en el panel aplica EXACTAMENTE el commit que se
    # ofrecio (TARGET_COMMIT), no lo que haya en la rama al momento de aplicar, y ese commit tiene que estar
    # publicado en la rama. Sin TARGET_COMMIT (invocacion a mano) se sigue la punta de la rama, como siempre.
    DESTINO="origin/$BRANCH"
    if [ -n "${TARGET_COMMIT:-}" ]; then
        if ! [[ "$TARGET_COMMIT" =~ ^[0-9a-f]{40}$ ]] || ! git -C "$INSTALL_DIR" merge-base --is-ancestor "$TARGET_COMMIT" "origin/$BRANCH" 2>/dev/null; then
            fail "El commit aprobado ($TARGET_COMMIT) no pertenece a origin/$BRANCH; no se actualiza."
        fi
        DESTINO="$TARGET_COMMIT"
    fi
    git -C "$INSTALL_DIR" reset --hard --quiet "$DESTINO"

    # El reset de arriba acaba de sobrescribir este mismo script EN DISCO si
    # $0 es (o es una copia de) $INSTALL_DIR/install-nativo.sh -el caso
    # tipico de re-ejecutarlo directamente sobre una instalacion existente
    # para actualizar, en vez de pasar por upgrade-nativo.sh-. Bash ya
    # cargo en memoria la version VIEJA de todo lo que viene despues (pasos
    # 5 en adelante: pgvector, sudoers, systemd, backend, frontend,
    # reinicio de servicios), y seguiria ejecutando esa logica vieja aunque
    # los archivos ya cambiaron por debajo -mismo bug de fondo que motivo
    # crear upgrade-nativo.sh como script aparte (ver docs/actualizacion.md),
    # que hasta ahora dependia de invocar SIEMPRE esta copia desde un
    # proceso nuevo para evitarlo. Relanzando aca mismo, install-nativo.sh
    # queda seguro de re-ejecutar directamente tambien, no solo a traves de
    # upgrade-nativo.sh. SQUIDMGR_INSTALL_REEXEC corta la recursion: la
    # segunda pasada repite este mismo bloque de git (rapido y sin efecto,
    # ya esta al dia) pero no vuelve a relanzarse.
    if [ -z "${SQUIDMGR_INSTALL_REEXEC:-}" ]; then
        info "Continuando con el codigo ya actualizado (proceso nuevo)..."
        export SQUIDMGR_INSTALL_REEXEC=1
        export INSTALL_DIR BRANCH
        exec bash "$INSTALL_DIR/install-nativo.sh"
    fi
else
    mkdir -p "$(dirname "$INSTALL_DIR")"
    # Esperar a que el DNS resuelva de verdad, no una cantidad fija de
    # segundos: el reinicio de systemd-resolved que dispara needrestart tras
    # el apt-get de mas arriba puede tardar mas de lo que un margen fijo
    # cubre, y eso era lo que hacia fallar el clon con el DNS ya recuperado
    # unos segundos despues (justo lo que se ve al volver a clonar a mano
    # inmediatamente despues de que el instalador se rinda).
    HOST_REPO="$(echo "$REPO_URL" | sed -E 's#^[a-z]+://([^/]+)/.*#\1#')"
    DNS_LISTO=0
    for _ in $(seq 1 30); do
        if getent hosts "$HOST_REPO" >/dev/null 2>&1; then
            DNS_LISTO=1
            break
        fi
        sleep 2
    done
    [ "$DNS_LISTO" = "1" ] || warn "El DNS no resolvio $HOST_REPO en 60 s; se intenta clonar de todos modos."

    if ! git clone --branch "$BRANCH" "$REPO_URL" "$INSTALL_DIR"; then
        rm -rf "$INSTALL_DIR"
        fail "No se pudo clonar $REPO_URL (rama $BRANCH). Revisa el error de git de arriba: si es de DNS, prueba 'getent hosts $HOST_REPO' a mano. Si dice que la rama no existe ('Remote branch ... not found'), confirma que no haya quedado BRANCH=$BRANCH exportada de una sesion anterior ('echo \$BRANCH')."
    fi
fi
ok "Codigo en $INSTALL_DIR ($(git -C "$INSTALL_DIR" rev-parse --short HEAD))"

# El repo lo clona root, pero el backend corre como $APP_USER: git rechaza
# cualquier operacion sobre un repositorio cuyo dueño no coincide con quien
# lo consulta ("dubious ownership"), salvo que se declare una excepcion
# explicita. Sin esto, el panel (que ejecuta 'git rev-parse' para mostrar el
# commit desplegado en /health) lo veria siempre como "desconocido", aunque
# el .git este ahi. Se usa --system (no --global) porque $APP_USER no tiene
# permiso de escritura en su propio $HOME (que es $INSTALL_DIR, propiedad de
# root) para crear un .gitconfig ahi; --system la deja en /etc/gitconfig,
# que este script ya puede escribir por correr como root.
# Idempotente: --add sin comprobar sumaba una linea identica a /etc/gitconfig
# en cada upgrade.
git config --system --get-all safe.directory 2>/dev/null | grep -xF "$INSTALL_DIR" >/dev/null     || git config --system --add safe.directory "$INSTALL_DIR"

# ============================================
# 5. Base de datos
# ============================================
paso "5. Configurando PostgreSQL"

systemctl enable --now postgresql >/dev/null 2>&1 || true

DB_PASS="${DB_PASS:-$(openssl rand -hex 16)}"

if sudo -u postgres psql -tAc "SELECT 1 FROM pg_roles WHERE rolname='$DB_USER'" | grep 1 >/dev/null; then
    info "El rol $DB_USER ya existe; se actualiza su contrasena."
    sudo -u postgres psql -qc "ALTER ROLE \"$DB_USER\" WITH LOGIN PASSWORD '$DB_PASS';" >/dev/null
else
    sudo -u postgres psql -qc "CREATE ROLE \"$DB_USER\" WITH LOGIN PASSWORD '$DB_PASS';" >/dev/null
fi

if ! sudo -u postgres psql -tAc "SELECT 1 FROM pg_database WHERE datname='$DB_NAME'" | grep 1 >/dev/null; then
    # UTF8 explicito, no heredado de template1: sin esto la base sale con la
    # codificacion que initdb eligio segun el locale del sistema en el momento
    # de instalar postgresql, y en un servidor sin locale UTF-8 generado eso
    # es SQL_ASCII. Con SQL_ASCII, psycopg3 devuelve bytes en vez de str en
    # ciertas consultas, y SQLAlchemy revienta al detectar la version del
    # servidor ("cannot use a string pattern on a bytes-like object"): el
    # backend queda en crash-loop desde el primer arranque.
    #
    # template0 es obligatorio para fijar la codificacion: template1 ya trae
    # grabada la del cluster y no se puede pisar. El collate/ctype en C es a
    # proposito: UTF8 + C es una combinacion valida y evita depender de que el
    # servidor tenga generado un locale UTF-8, que es justo lo que falta
    # cuando aparece este error.
    sudo -u postgres createdb -O "$DB_USER" -E UTF8 -T template0 --lc-collate=C --lc-ctype=C "$DB_NAME"
fi
sudo -u postgres psql -qc "ALTER DATABASE \"$DB_NAME\" OWNER TO \"$DB_USER\";" >/dev/null

# El rol de la app ($DB_USER) no es superusuario a proposito -principio de
# menor privilegio-, y CREATE EXTENSION exige serlo. Se crea aca, como
# postgres, antes de que Alembic corra ninguna migracion: la migracion que
# usa esta extension no puede crearla ella misma con el rol de la app.
sudo -u postgres psql -d "$DB_NAME" -qc "CREATE EXTENSION IF NOT EXISTS vector;" >/dev/null
ok "Base de datos $DB_NAME lista (usuario $DB_USER)"

# ============================================
# 6. Squid
# ============================================
paso "6. Preparando Squid"

systemctl stop squid >/dev/null 2>&1 || true

mkdir -p "$CA_DIR" /var/log/squid /var/spool/squid /var/lib/ssl_crtd

# La CA con la que Squid firma los certificados que genera al interceptar.
if [ ! -f "$CA_DIR/squid-ca.crt" ] || [ ! -f "$CA_DIR/squid-ca.key" ]; then
    info "Generando la CA raiz de Squid (4096 bits, 10 anos)"
    openssl genrsa -out "$CA_DIR/squid-ca.key" 4096 2>/dev/null
    openssl req -new -x509 -key "$CA_DIR/squid-ca.key" -out "$CA_DIR/squid-ca.crt" \
        -days 3650 -subj "/C=US/ST=Proxy/L=Manager/O=SquidManager/CN=SquidManager CA" \
        -extensions v3_ca 2>/dev/null
    ok "CA generada en $CA_DIR/squid-ca.crt"
else
    ok "La CA ya existia; se conserva"
fi
chmod 600 "$CA_DIR/squid-ca.key"; chmod 644 "$CA_DIR/squid-ca.crt"
chown proxy:proxy "$CA_DIR/squid-ca.crt" "$CA_DIR/squid-ca.key"

# Base de certificados dinamicos. El directorio DEBE pertenecer a proxy: el
# helper hereda el usuario de Squid y si es de root no puede escribir su
# indice, que era el origen de los errores "Database search failure".
if [ ! -f "$CRTD_DIR/index.txt" ]; then
    info "Inicializando la base de certificados dinamicos"
    rm -rf "$CRTD_DIR"
    "$CERTGEN" -c -s "$CRTD_DIR" -M 4MB >/dev/null
fi
chown -R proxy:proxy /var/lib/ssl_crtd
chmod -R u+rwX /var/lib/ssl_crtd
ok "Base de certificados en $CRTD_DIR"

# Helper de autenticacion (htpasswd local + LDAP).
install -o root -g root -m 755 "$INSTALL_DIR/squid/auth_helper.py" \
    /usr/lib/squid/squidmanager_auth_helper
ok "Helper de autenticacion instalado"

# Helper de autenticacion Digest (RFC 2617), solo usuarios locales.
install -o root -g root -m 755 "$INSTALL_DIR/squid/digest_auth_helper.py" \
    /usr/lib/squid/squidmanager_digest_helper
ok "Helper de autenticacion Digest instalado"

# Helper de ACL externa: pertenencia a un grupo de LDAP/Active Directory.
install -o root -g root -m 755 "$INSTALL_DIR/squid/ldap_group_helper.py" \
    /usr/lib/squid/squidmanager_ldap_group_helper
ok "Helper de grupos LDAP instalado"

# Helper de ACL externa: listas de bloqueo de dominios grandes (HaGeZi, una
# blocklist subida a mano). Reemplaza la ACL nativa `dstdomain "archivo"`
# -que obliga a Squid a cargar la lista entera en memoria en cada parseo,
# la use o no una regla- por una consulta a un índice SQLite por request.
# Verificado en vivo, 2026-09-27: con una lista de ~5.9M dominios en uso
# real, `squid -k parse` tardaba mas de un minuto solo por esa carga; con
# el helper, no depende del tamaño de la lista. Ver domain_index_service.py
# y squid/domain_block_helper.py.
install -o root -g root -m 755 "$INSTALL_DIR/squid/domain_block_helper.py" \
    /usr/lib/squid/squidmanager_domain_helper
ok "Helper de listas de bloqueo de dominios instalado"

# Helper de ACL externa: mensaje fijo (motivo de deny_info por regla, ver
# config_generator.py y squid/static_message_helper.py).
install -o root -g root -m 755 "$INSTALL_DIR/squid/static_message_helper.py" \
    /usr/lib/squid/squidmanager_static_message_helper
ok "Helper de motivo de bloqueo instalado"

# Pagina de bloqueo personalizada (deny_info, ver config_generator.py):
# mismo nombre en cada idioma que ya sirve squid-langpack, para que Squid
# elija sola cual mostrar -exactamente igual que ya hace con sus propias
# paginas ERR_ACCESS_DENIED-.
for _idioma in es en pt; do
    if [ -d "/usr/share/squid-langpack/$_idioma" ] && [ -f "$INSTALL_DIR/squid/errors/$_idioma/ERR_SQUIDMANAGER_DENIED" ]; then
        install -o root -g root -m 644 \
            "$INSTALL_DIR/squid/errors/$_idioma/ERR_SQUIDMANAGER_DENIED" \
            "/usr/share/squid-langpack/$_idioma/ERR_SQUIDMANAGER_DENIED"
    fi
done
ok "Pagina de bloqueo personalizada instalada"

# Timeout de arranque mas generoso: con listas de dominio grandes
# habilitadas (las use o no una regla todavia, y sobre todo antes de que el
# helper de arriba pueda migrarlas -ver domain_index_service.py-, o para
# una instalacion que decida no usarlo), Squid puede tardar en el propio
# ExecStartPre (`squid -z`) y en el arranque real mas de lo que systemd
# espera por defecto (90s). Sin este margen, systemd mata el proceso a
# mitad de un parseo legitimo y Squid queda en 'failed' sin poder
# recuperarse solo -reproducido en vivo, 2026-09-27, con una ACL de ~5.9M
# dominios: el propio `squid -k parse` tardo 67s el solo-.
mkdir -p /etc/systemd/system/squid.service.d
cat > /etc/systemd/system/squid.service.d/squidmanager-timeout.conf <<'EOF'
[Service]
TimeoutStartSec=600
EOF
ok "Timeout de arranque de Squid ampliado (600s)"

# Kerberos/Negotiate: el helper negotiate_kerberos_auth usa libkrb5, que sin
# un /etc/krb5.conf usa valores por defecto que en Ubuntu 24.04 (MIT Kerberos
# 1.20) rechazan RC4-HMAC -el tipo de cifrado mas comun en un AD real- con
# "Bad encryption type", y ademas elimino el soporte de DES del todo. El panel
# escribe /etc/squid/krb5.conf (junto al resto de su configuracion, en el
# volumen/directorio que ya gobierna) cuando se activa Kerberos; esta variable
# le dice al proceso de Squid donde leerlo, sin tocar el /etc/krb5.conf del
# sistema por si algo mas en la maquina lo usa. Comprobado en vivo contra un
# AD real: sin esto, la autenticacion Negotiate fallaba siempre pidiendo
# usuario y contrasena pese a un keytab correcto.
mkdir -p /etc/systemd/system/squid.service.d
cat > /etc/systemd/system/squid.service.d/squidmanager-kerberos.conf <<'EOF'
[Service]
Environment=KRB5_CONFIG=/etc/squid/krb5.conf
EOF
systemctl daemon-reload
ok "Variable KRB5_CONFIG configurada para Squid (Kerberos/Negotiate)"

# /etc/squid pertenece al grupo proxy y el panel escribe ahi. El bit setgid
# hace que todo lo que se cree dentro herede el grupo, que es lo que permite a
# Squid leer los ficheros que escribe el panel sin necesidad de chown.
chown root:proxy /etc/squid
chmod 2770 /etc/squid

# Configuracion minima para que Squid arranque; el panel escribira la de
# verdad en el primer «Aplicar cambios».
# El paquete instala su propio squid.conf de ejemplo, de casi 10.000 lineas.
# Hay que reconocerlo y sustituirlo: si se conserva, Squid arranca con la
# politica de fabrica (deja pasar a localhost sin autenticar) y el panel parece
# instalado cuando en realidad no gobierna nada.
es_config_de_fabrica() {
    [ -f /etc/squid/squid.conf ] || return 0
    [ -s /etc/squid/squid.conf ] || return 0
    grep -q "SquidManager" /etc/squid/squid.conf 2>/dev/null && return 1
    head -3 /etc/squid/squid.conf 2>/dev/null | grep -i "WELCOME TO SQUID" >/dev/null && return 0
    [ -f /etc/squid/squid.conf.default ] && cmp -s /etc/squid/squid.conf /etc/squid/squid.conf.default && return 0
    return 1
}

# Mismo chequeo y mismo motivo que el de WEB_PORT mas abajo (ver ese
# comentario): en un servidor compartido, PROXY_PORT tambien puede chocar
# con algo ajeno a esta instalacion. Si ya lo tiene nuestro propio Squid
# (una reinstalacion sobre el mismo puerto) no es un conflicto.
if command -v ss >/dev/null 2>&1; then
    # "|| true": con `pipefail`, que el puerto este LIBRE (grep sin match,
    # el caso normal y esperado en la inmensa mayoria de instalaciones) hace
    # que grep devuelva 1 y aborte el script ENTERO en silencio por el 'set
    # -e' de mas arriba -bug real, encontrado probando esto mismo en vivo
    # (un servidor compartido de un usuario, 2026-09-13): con el puerto de Squid libre, la
    # instalacion se cortaba aca sin ningun mensaje de error.
    _titular_puerto_proxy="$(ss -Htlnp "( sport = :${PROXY_PORT} )" 2>/dev/null | grep -oP 'users:\(\("\K[^"]+' | head -1 || true)"
    if [ -n "$_titular_puerto_proxy" ] && [ "$_titular_puerto_proxy" != "squid" ]; then
        fail "El puerto ${PROXY_PORT} ya esta en uso por otro proceso en este servidor ('$_titular_puerto_proxy', no relacionado con SquidManager -revisa con: ss -tlnp | grep :${PROXY_PORT}). Elige otro puerto libre, por ejemplo: PROXY_PORT=3129 BRANCH=$BRANCH bash $0"
    fi
fi

if es_config_de_fabrica; then
    cat > /etc/squid/squid.conf <<EOF
# SquidManager - Configuracion inicial temporal
http_port ${PROXY_PORT}
# Este arranque NIEGA todo salvo localhost, a proposito. Es la configuracion
# que rige entre que Squid arranca y que el panel escribe la definitiva con
# autenticacion. Permitir aqui la LAN dejaba un proxy ABIERTO a 10/8,
# 172.16/12 y 192.168/16 hasta que alguien pulsara "aplicar" en el panel.
acl SSL_ports port 443
acl Safe_ports port 80
acl Safe_ports port 443
acl CONNECT method CONNECT
http_access deny !Safe_ports
http_access deny CONNECT !SSL_ports
http_access allow localhost
http_access deny all
cache_mem 128 MB
access_log stdio:/var/log/squid/access.log
cache_log /var/log/squid/cache.log
cache_store_log none
coredump_dir /var/spool/squid
visible_hostname squidmanager
error_default_language es
# De la rotacion se encarga logrotate, no Squid.
logfile_rotate 0
EOF
    ok "Configuracion inicial escrita (puerto ${PROXY_PORT})"
else
    ok "Se conserva el squid.conf existente"
fi
# El propietario es el panel, que reescribe este fichero cada vez que se
# aplican cambios; Squid lo lee por grupo. Con propietario root y 640 el panel
# podia leerlo pero no escribirlo, y «Aplicar cambios» fallaba con un 500.
chown "$APP_USER":proxy /etc/squid/squid.conf; chmod 640 /etc/squid/squid.conf

chown -R proxy:proxy /var/log/squid /var/spool/squid
[ -d /var/spool/squid/00 ] || $SQUID_BIN -z --foreground >/dev/null 2>&1 || true

# Rotacion de logs. El fichero del paquete se aparta: el nuestro es el que
# fuerza a Squid a reabrir el log, sin lo cual el panel se queda a cero.
#
# La copia del paquete NO se guarda dentro de /etc/logrotate.d/: logrotate
# procesa TODOS los ficheros de ese directorio, marcador "SquidManager" o
# no -guardarla ahi como "squid.dpkg-orig" (bug real encontrado en la
# auditoria QA 2026-09-20) hacia que logrotate viera dos secciones para
# /var/log/squid/*.log y fallara entero con "duplicate log entry", dejando
# el timer diario en estado failed indefinidamente.
if [ -f /etc/logrotate.d/squid ] && ! grep -q "SquidManager" /etc/logrotate.d/squid 2>/dev/null; then
    mkdir -p /etc/squid/backups
    mv /etc/logrotate.d/squid /etc/squid/backups/logrotate.squid.dpkg-orig
    info "El logrotate del paquete se guardo como /etc/squid/backups/logrotate.squid.dpkg-orig"
fi
install -o root -g root -m 644 "$INSTALL_DIR/squid/squid-logrotate.native" /etc/logrotate.d/squid
ok "Rotacion diaria de logs configurada"

# Consolidacion mensual de los logs ya archivados (almacenamiento en frio,
# aparte de la rotacion diaria de arriba: no toca el archivo activo que lee
# el panel). Va a /etc/cron.monthly porque run-parts ya ejecuta todo lo que
# hay ahi una vez al mes, sin tener que declarar una entrada de cron propia.
install -o root -g root -m 755 "$INSTALL_DIR/squid/consolidate-monthly-logs.sh" \
    /etc/cron.monthly/squidmanager-log-archive

# Indexador de estadisticas del mes consolidado (index.json), usado por el
# modulo de historico del panel. Fuera de cron.monthly a proposito: es una
# libreria que invoca el script de arriba, no una tarea que deba correr sola.
mkdir -p /usr/local/lib/squidmanager
install -o root -g root -m 755 "$INSTALL_DIR/squid/build_monthly_index.py" \
    /usr/local/lib/squidmanager/build_monthly_index.py

# Borrado de un mes historico desde el panel (boton "eliminar" en la pantalla
# de Historico): el backend corre sin permiso de escritura en
# /var/log/squid a proposito (ver backend/entrypoint.sh), asi que esto se
# hace via sudo -n contra un script angosto y validado, no con un rm directo
# del propio backend. Mismo directorio que el indexador de arriba.
install -o root -g root -m 755 "$INSTALL_DIR/squid/delete_historical_month.sh" \
    /usr/local/lib/squidmanager/delete_historical_month.sh
install -o root -g root -m 755 "$INSTALL_DIR/squid/disconnect_client.sh" \
    /usr/local/lib/squidmanager/disconnect_client.sh
ok "Consolidacion mensual de logs archivados configurada"

# Backup diario de la base de datos y purga mensual de la auditoria (auditoria 2026-12-24, OBS-2). El backup corre
# como root desde una copia propiedad de root (no la del checkout); la purga, como el usuario de la aplicacion, que ya
# puede leer el .env. No se pisa un /etc/cron.d/squidmanager que ya exista: puede estar editado.
install -o root -g root -m 755 "$INSTALL_DIR/backup-database.sh" /usr/local/lib/squidmanager/backup-database.sh
if [ ! -e /etc/cron.d/squidmanager ]; then
    cat > /etc/cron.d/squidmanager <<EOF
# SquidManager: copias y purga programadas por install-nativo.sh. Para cambiarlas, editar o borrar este archivo.
SHELL=/bin/bash
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
30 2 * * * root PROJECT_DIR=$INSTALL_DIR /usr/local/lib/squidmanager/backup-database.sh >> /var/log/squidmanager-backup.log 2>&1
0 3 1 * * ${APP_USER} cd $INSTALL_DIR/backend && set -a && . ../.env && set +a && .venv/bin/python -m scripts.purge_audit_log >> /tmp/squidmanager-purge.log 2>&1
EOF
    chmod 644 /etc/cron.d/squidmanager
    ok "Backup diario (02:30) y purga mensual de la auditoria programados en /etc/cron.d/squidmanager"
fi

# ============================================
# 7. Permisos del panel sobre Squid
# ============================================
paso "7. Concediendo permisos al panel"

# Casi sin comodines a proposito: son las ordenes exactas que ejecuta el
# backend, y nada mas. Es bastante menos de lo que concede montar el socket de
# Docker, que es lo que hace falta en el otro modo. La unica con argumento libre
# es la de terminar la conexion de un cliente: pasa por disconnect_client.sh,
# que acepta exactamente una IP de host valida (el comodin de sudo, en cambio,
# admite cualquier resto de argumentos: auditoria 2026-12-24, DEP-5).
cat > /etc/sudoers.d/squidmanager <<EOF
# Permisos minimos del panel SquidManager sobre Squid.
${APP_USER} ALL=(root) NOPASSWD: ${SQUID_BIN} -f /etc/squid/squid.conf -k reconfigure
${APP_USER} ALL=(root) NOPASSWD: ${SQUID_BIN} -k parse -f /etc/squid/squid.conf.candidate
${APP_USER} ALL=(root) NOPASSWD: /usr/bin/systemctl restart squid
${APP_USER} ALL=(root) NOPASSWD: /usr/local/lib/squidmanager/disconnect_client.sh *
# Actualizaciones (ver docs/actualizaciones-automaticas.md): el panel NUNCA ejecuta la
# actualizacion en si, solo puede adelantar CUANDO este script -que decide
# por su cuenta si corresponde actuar, leyendo el estado que el propio panel
# dejo- se fija esa condicion. Sin argumentos: no hay forma de pedirle otra
# cosa distinta de "revisa ahora".
${APP_USER} ALL=(root) NOPASSWD: /usr/local/lib/squidmanager/autoupdate-check.sh
# Borrado de un mes historico de logs (ver el script: valida year/month antes
# de tocar nada, y confirma que la ruta resuelta sigue dentro de
# archive/historical antes del rm -rf).
${APP_USER} ALL=(root) NOPASSWD: /usr/local/lib/squidmanager/delete_historical_month.sh [0-9][0-9][0-9][0-9] [0-9][0-9]
EOF
chmod 440 /etc/sudoers.d/squidmanager
visudo -cf /etc/sudoers.d/squidmanager >/dev/null || fail "El fichero de sudoers generado no es valido."
ok "sudoers: 6 ordenes concedidas a $APP_USER"

# El script que de verdad aplica la actualizacion (root, invocado por el
# temporizador de abajo o bajo demanda via la linea de sudoers de arriba).
# Mismo directorio que build_monthly_index.py: una libreria del sistema, no
# parte del checkout que git pueda tocar en caliente.
install -o root -g root -m 700 "$INSTALL_DIR/autoupdate-check.sh" \
    /usr/local/lib/squidmanager/autoupdate-check.sh

# Temporizador que revisa cada minuto si hay una actualizacion aprobada y
# ya vencida. Es la unica forma en la que una actualizacion se aplica sola:
# el panel web jamas ejecuta nada con privilegios (ver la nota de diseno en
# autoupdate-check.sh y en app/services/update_service.py).
cat > /etc/systemd/system/squidmanager-autoupdate.service <<'EOF'
[Unit]
Description=SquidManager - Comprobar y aplicar actualizacion aprobada

[Service]
Type=oneshot
EnvironmentFile=-/etc/squidmanager/proxy.env
ExecStart=/usr/local/lib/squidmanager/autoupdate-check.sh
EOF

cat > /etc/systemd/system/squidmanager-autoupdate.timer <<'EOF'
[Unit]
Description=SquidManager - Revisar actualizaciones pendientes cada minuto

[Timer]
OnBootSec=1min
OnUnitActiveSec=1min
AccuracySec=10s

[Install]
WantedBy=timers.target
EOF

systemctl daemon-reload
systemctl enable --now squidmanager-autoupdate.timer >/dev/null 2>&1 \
    || warn "No se pudo activar squidmanager-autoupdate.timer"
ok "Temporizador de actualizaciones activo (cada minuto)"

# ============================================
# 8. Backend
# ============================================
paso "8. Instalando el backend"

cd "$INSTALL_DIR/backend"
# El venv pertenece a $APP_USER (el backend corre con ese usuario): si root ejecutara `pip` dentro de el,
# cualquier .pth o sitecustomize.py que ese usuario hubiera dejado en site-packages se ejecutaria como
# root en cada actualizacion (escalada de privilegios). Todo lo del venv se hace como $APP_USER.
chown "$APP_USER":"$(id -gn "$APP_USER")" "$INSTALL_DIR/backend"
[ -d .venv ] && chown -R "$APP_USER":"$(id -gn "$APP_USER")" .venv
como_app() { runuser -u "$APP_USER" -- env HOME=/tmp PIP_CACHE_DIR=/tmp/pip-cache-squidmgr "$@"; }
python3 -c "import sys; sys.exit(sys.version_info < (3, 11))" \
    || fail "Hace falta Python 3.11 o mas nuevo (este sistema tiene $(python3 -V 2>&1)). Ubuntu 22.04 trae 3.10: usa Ubuntu 24.04 o Debian 12."
como_app python3 -m venv .venv
como_app .venv/bin/pip install --quiet --upgrade pip
# python-jose (y sus propias transitivas ecdsa/rsa) se reemplazo por PyJWT
# -ver requirements.txt-, pero un venv que ya existia de antes de ese cambio
# lo sigue teniendo instalado: "pip install -r requirements.txt" no
# desinstala lo que ya no esta en el archivo, solo instala/actualiza lo que
# si esta. Sin este paso, cada actualizacion de una instalacion existente
# imprimia una advertencia de conflicto de dependencias que parece un error
# real (pyasn1 0.6.4 vs lo que python-jose exige) pero no lo es -el import
# nunca choca porque son paquetes con nombres distintos (jose vs jwt)-;
# igual, mejor un venv limpio que una advertencia confusa en cada upgrade.
como_app .venv/bin/pip uninstall -y python-jose ecdsa rsa >/dev/null 2>&1 || true
como_app .venv/bin/pip install --quiet -r requirements.txt || fail "No se pudieron instalar las dependencias de Python."
ok "Entorno virtual listo"

SECRET_KEY="${SECRET_KEY:-$(openssl rand -hex 32)}"
# Cifra en reposo las credenciales de terceros (LDAP, SMTP, Telegram, IA,
# proxy padre, keytab) -deliberadamente una clave DISTINTA de SECRET_KEY,
# ver la nota en .env.example. Preservada entre actualizaciones por el
# bucle de arriba, igual que SECRET_KEY: regenerarla dejaria indescifrable
# cualquier credencial ya cifrada con la anterior.
DATA_KEY="${DATA_KEY:-$(openssl rand -hex 32)}"
ADMIN_INITIAL_PASSWORD="${ADMIN_INITIAL_PASSWORD:-$(openssl rand -base64 12 | tr -d '/+=' | cut -c1-14)}"
ACCESS_TOKEN_EXPIRE_MINUTES="${ACCESS_TOKEN_EXPIRE_MINUTES:-480}"
BCRYPT_COST="${BCRYPT_COST:-12}"
TRUSTED_PROXY_HOSTS="${TRUSTED_PROXY_HOSTS:-localhost}"
DEBUG="${DEBUG:-false}"
# CONTACT_EMAIL se conserva tal cual estaba en el .env previo, incluso VACIO (vacio = no enviar el formulario
# de Contacto por correo), por eso no pasa por el bucle de arriba, que ignora los valores vacios.
if [ -z "${CONTACT_EMAIL+x}" ]; then
    if [ -f "$_ENV_PREVIO" ] && grep -q "^CONTACT_EMAIL=" "$_ENV_PREVIO"; then
        CONTACT_EMAIL="$(grep -m1 "^CONTACT_EMAIL=" "$_ENV_PREVIO" | cut -d= -f2-)"
    else
        CONTACT_EMAIL=""  # instalacion nueva: no se envia a nadie (auditoria 2026-12-24, PRI-1)
    fi
fi

cat > "$INSTALL_DIR/.env" <<EOF
# Generado por install-nativo.sh el $(date -Iseconds)
DEPLOY_MODE=native
NATIVE_SQUID_SERVICE=squid
DATABASE_URL=postgresql+psycopg://${DB_USER}:${DB_PASS}@127.0.0.1:5432/${DB_NAME}
SECRET_KEY=${SECRET_KEY}
DATA_KEY=${DATA_KEY}
ACCESS_TOKEN_EXPIRE_MINUTES=${ACCESS_TOKEN_EXPIRE_MINUTES}
ADMIN_INITIAL_PASSWORD=${ADMIN_INITIAL_PASSWORD}
BCRYPT_COST=${BCRYPT_COST}
CORS_ORIGINS=${CORS_ORIGINS:-}
TRUSTED_PROXY_HOSTS=${TRUSTED_PROXY_HOSTS}
DEBUG=${DEBUG}
CONTACT_EMAIL=${CONTACT_EMAIL}
SALIENTES_DENEGADAS=${SALIENTES_DENEGADAS:-169.254.0.0/16,fe80::/10,0.0.0.0/8}
CATEGORIAS_PERMITIR_PRIVADAS=${CATEGORIAS_PERMITIR_PRIVADAS:-false}
SQUID_CONFIG_PATH=/etc/squid/squid.conf
WEB_PORT=${WEB_PORT}
WEB_TLS_PORT=${WEB_TLS_PORT}
WEB_HTTP_REDIRECT=${WEB_HTTP_REDIRECT}
# PROXY_PORT no se escribe a proposito: en modo nativo el puerto vive solo
# en el squid.conf, y aqui solo lo lee docker-compose. Tenerlo aqui era una
# segunda copia que nadie actualizaba y que mentia en cuanto se cambiaba el
# puerto desde el panel.
EOF
chown root:"$(id -gn "$APP_USER")" "$INSTALL_DIR/.env"
chmod 640 "$INSTALL_DIR/.env"
ok "Fichero .env escrito"

chown -R "$APP_USER":"$(id -gn "$APP_USER")" "$INSTALL_DIR/backend"

cat > /etc/systemd/system/squidmanager.service <<EOF
[Unit]
Description=SquidManager - API del panel
After=network.target postgresql.service
Wants=postgresql.service

[Service]
Type=simple
User=${APP_USER}
Group=$(id -gn "$APP_USER")
WorkingDirectory=${INSTALL_DIR}/backend
EnvironmentFile=${INSTALL_DIR}/.env
# Proxy corporativo (lo crea install-tras-proxy.sh --nativo); el guion hace que sea opcional.
EnvironmentFile=-/etc/squidmanager/proxy.env
ExecStart=${INSTALL_DIR}/backend/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port ${API_PORT} --proxy-headers
Restart=on-failure
RestartSec=5

# El panel escribe en /etc/squid y lee los logs de Squid; el resto del sistema
# no tiene por que estar a su alcance.
NoNewPrivileges=no
ProtectHome=yes
PrivateTmp=yes

[Install]
WantedBy=multi-user.target
EOF
ok "Unidad systemd creada"

# ============================================
# 9. Frontend
# ============================================
paso "9. Compilando el panel web"

# Auditoria 2026-12-24 (DEP-6): npm ejecuta scripts de cientos de paquetes de terceros, asi que la compilacion
# corre como "nobody" en una copia temporal (sin acceso a la instalacion ni al .env) y con "npm ci" (exactamente lo
# fijado en package-lock.json, con sus hashes). Solo el dist/ resultante vuelve, como root.
_BUILD_DIR="$(mktemp -d)"
cp -a "$INSTALL_DIR/frontend/." "$_BUILD_DIR/"
rm -rf "$_BUILD_DIR/node_modules" "$_BUILD_DIR/dist"
chown -R nobody:"$(id -gn nobody)" "$_BUILD_DIR"
COMO_NOBODY=(runuser -u nobody -- env HOME="$_BUILD_DIR" npm_config_cache="$_BUILD_DIR/.npm-cache")
cd "$_BUILD_DIR"
# npm 9 (el que trae Ubuntu 24.04) NO envia las credenciales de un proxy con usuario y clave
# (responde 407 aunque curl y pip si funcionen con la misma URL: comprobado con un proxy
# autenticado). Con ese caso se usa una copia de npm 10, bajada con curl, solo para compilar.
NPM_CMD=(npm)
if [[ "${https_proxy:-${HTTPS_PROXY:-}}" == *@* ]]; then
    _NPM_MAYOR="$(npm --version 2>/dev/null | cut -d. -f1)"
    if [ "${_NPM_MAYOR:-0}" -lt 10 ]; then
        info "npm $(npm --version) no envia las credenciales del proxy: se usa una copia de npm 10 solo para compilar el panel."
        _NPM10_DIR="$(mktemp -d)"
        # Integridad publicada por el registro para npm 10.9.2, fijada aqui (DEP-6).
        _NPM10_SHA512="iriPEPIkoMYUy3F6f3wwSZAU93E0Eg6cHwIR6jzzOXWSy+SD/rOODEs74cVONHKSx2obXtuUoyidVEhISrisgQ=="
        if curl -fsSL -o "$_NPM10_DIR/npm.tgz" https://registry.npmjs.org/npm/-/npm-10.9.2.tgz \
           && [ "$(openssl dgst -sha512 -binary "$_NPM10_DIR/npm.tgz" | base64 -w0)" = "$_NPM10_SHA512" ] \
           && tar xzf "$_NPM10_DIR/npm.tgz" -C "$_NPM10_DIR" && [ -f "$_NPM10_DIR/package/bin/npm-cli.js" ]; then
            chmod -R a+rX "$_NPM10_DIR"
            NPM_CMD=(node "$_NPM10_DIR/package/bin/npm-cli.js")
        else
            warn "No se pudo bajar (o verificar) npm 10 por el proxy; se intenta con el npm del sistema."
        fi
    fi
fi
_NPM_LOG="$(mktemp)"
"${COMO_NOBODY[@]}" "${NPM_CMD[@]}" ci --silent --no-audit --no-fund >"$_NPM_LOG" 2>&1 \
    || { tail -n 8 "$_NPM_LOG" >&2; fail "npm ci fallo. Si el servidor sale por un proxy, revisa /etc/squidmanager/proxy.env (docs/instalacion-tras-proxy.md)."; }
"${COMO_NOBODY[@]}" "${NPM_CMD[@]}" run build >"$_NPM_LOG" 2>&1 || { tail -n 8 "$_NPM_LOG" >&2; fail "La compilacion del frontend fallo."; }
rm -f "$_NPM_LOG"
[ -f dist/index.html ] || fail "La compilacion no genero dist/index.html."
rm -rf "$INSTALL_DIR/frontend/dist"
cp -R dist "$INSTALL_DIR/frontend/dist"
chown -R root:root "$INSTALL_DIR/frontend/dist"
cd "$INSTALL_DIR/frontend"
rm -rf "$_BUILD_DIR" "${_NPM10_DIR:-}"
ok "Panel compilado en $INSTALL_DIR/frontend/dist"

# En un servidor compartido (con otros servicios en el mismo host, no solo
# SquidManager) el WEB_PORT por defecto puede chocar con algo que no tiene
# nada que ver con esta instalacion -bug real, encontrado en vivo
# (un servidor compartido de un usuario, 2026-09-13): el puerto 3000 ya lo ocupaba un contenedor
# de Grafana ajeno por completo. Sin este chequeo, la instalacion llegaba
# hasta el ultimo paso (10) dando todo lo anterior por bueno, y recien ahi
# nginx quedaba en estado "failed" con un bind() a mitad de un log que hay
# que ir a buscar -en vez de parar aca, antes de tocar nada de nginx, con
# un mensaje que dice exactamente que puerto elegir en su lugar. Si el
# puerto ya lo tiene NUESTRO propio nginx (una reinstalacion/upgrade sobre
# el mismo puerto), no es un conflicto: seguir sirviendo el mismo puerto en
# un reload es justamente lo esperado.
if command -v ss >/dev/null 2>&1; then
    # "|| true": mismo motivo que en el chequeo de PROXY_PORT mas arriba -
    # con el puerto LIBRE (el caso normal), grep sin match aborta el script
    # entero en silencio por 'pipefail' + 'set -e', sin este escape.
    _titular_puerto="$(ss -Htlnp "( sport = :${WEB_PORT} )" 2>/dev/null | grep -oP 'users:\(\("\K[^"]+' | head -1 || true)"
    if [ -n "$_titular_puerto" ] && [ "$_titular_puerto" != "nginx" ]; then
        fail "El puerto ${WEB_PORT} ya esta en uso por otro proceso en este servidor ('$_titular_puerto', no relacionado con SquidManager -revisa con: ss -tlnp | grep :${WEB_PORT}). Elige otro puerto libre, por ejemplo: WEB_PORT=3001 BRANCH=$BRANCH bash $0"
    fi
fi

# nginx sirve los estaticos y hace de pasarela hacia la API, igual que en el
# modo Docker: el backend nunca se expone directamente.
# Certificado del panel: uno propio en /etc/squidmanager/tls (panel.crt + panel.key) o, si no hay, autofirmado.
TLS_DIR=/etc/squidmanager/tls
install -d -m 700 "$TLS_DIR"
if [ ! -s "$TLS_DIR/panel.crt" ] || [ ! -s "$TLS_DIR/panel.key" ]; then
    _FQDN="$(hostname -f 2>/dev/null || hostname)"
    # El CN admite como mucho 64 caracteres y openssl falla con un FQDN mas largo (pasaba en los runners de GitHub):
    # el CN lleva el nombre corto y el FQDN completo va en el SAN, que es lo que comprueban los navegadores.
    _CN="${_FQDN%%.*}"; _CN="${_CN:0:64}"
    openssl req -x509 -newkey rsa:2048 -nodes -days 825 -subj "/CN=${_CN:-localhost}" \
        -addext "subjectAltName=DNS:${_FQDN},DNS:localhost,IP:127.0.0.1" \
        -keyout "$TLS_DIR/panel.key" -out "$TLS_DIR/panel.crt" 2>/dev/null \
        || fail "No se pudo crear el certificado del panel en $TLS_DIR"
    chmod 600 "$TLS_DIR/panel.key"
    ok "Certificado autofirmado del panel creado en $TLS_DIR (puedes reemplazarlo por uno propio)"
fi
cat > /etc/nginx/sites-available/squidmanager <<EOF
# X-Forwarded-Proto: el del proxy de confianza que termina TLS delante del panel (PANEL_PROXY_CONFIABLE, una red);
# de cualquier otro cliente se ignora y vale el esquema real (auditoria 2026-12-24, DEP-9: antes siempre \$scheme,
# es decir «http» detras de un terminador TLS).
geo \$proxy_confiable {
    default 0;
    ${PANEL_PROXY_CONFIABLE:-127.0.0.1/32} 1;
}
map "\$proxy_confiable:\$http_x_forwarded_proto" \$proto_cliente {
    "~^1:(?<p>https?)$" \$p;
    default \$scheme;
}

server {
    listen ${WEB_PORT};
    listen [::]:${WEB_PORT};
    listen ${WEB_TLS_PORT} ssl;
    listen [::]:${WEB_TLS_PORT} ssl;
    ssl_certificate     ${TLS_DIR}/panel.crt;
    ssl_certificate_key ${TLS_DIR}/panel.key;
    ssl_protocols TLSv1.2 TLSv1.3;
    server_name _;
    # Con WEB_HTTP_REDIRECT=1, el HTTP va a HTTPS (salvo /health, que consultan las comprobaciones locales).
    set \$redirigir_https "${WEB_HTTP_REDIRECT}";
    if (\$scheme = https) { set \$redirigir_https 0; }
    if (\$uri = /health) { set \$redirigir_https 0; }
    if (\$redirigir_https = 1) { return 301 https://\$host:${WEB_TLS_PORT}\$request_uri; }
    root ${INSTALL_DIR}/frontend/dist;
    index index.html;

    server_tokens off;
    add_header X-Frame-Options "DENY" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header Referrer-Policy "same-origin" always;
    add_header Permissions-Policy "camera=(), microphone=(), geolocation=(), payment=()" always;

    # Misma CSP que frontend/nginx.conf (modo Docker): faltaba aqui, y el
    # mismo panel quedaba con distinta postura de seguridad segun como se
    # instalara (auditoria 2026-09-14, hallazgo 11-002). Ver ahi el porque de
    # cada directiva ('unsafe-inline' en style-src, Google Fonts, sin HSTS).
    add_header Content-Security-Policy "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'" always;

    gzip on;
    gzip_vary on;
    gzip_comp_level 5;
    gzip_min_length 512;
    gzip_types text/plain text/css application/json application/javascript text/xml application/xml application/xml+rss text/javascript image/svg+xml;

    # 2m por defecto (la API es JSON pequeño); las subidas de archivos tienen su propia location con 250m.
    client_max_body_size 2m;  # el resto de la API es JSON pequeño: un cuerpo grande sin autenticar no se almacena

    # Sin esta regla, /health cae en el catch-all de la SPA y devuelve 200 con
    # el HTML del panel: un monitor externo veria verde con el backend muerto.
    location = /health {
        proxy_pass http://127.0.0.1:${API_PORT}/health;
        access_log off;
    }

    # Subidas de archivos: hasta 250m (acompaña MAX_UPLOAD_BYTES de acls.py y backup.py).
    # Antes de aceptar un cuerpo de hasta 250 MB se comprueba la sesión (auditoría 2026-12-24, INJ-8): sin token
    # válido, 401 sin leer el cuerpo.
    location = /_sesion {
        internal;
        proxy_pass http://127.0.0.1:${API_PORT}/api/auth/me;
        proxy_pass_request_body off;
        proxy_set_header Content-Length "";
    }

    location ~ ^/api/(acls/bulk-domains|backup/|kerberos/keytab|proxy-users/import) {
        auth_request /_sesion;
        client_max_body_size 250m;
        proxy_pass http://127.0.0.1:${API_PORT};
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$proto_cliente;
        proxy_read_timeout 600s;
    }

    location /api/ {
        proxy_pass http://127.0.0.1:${API_PORT};
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$proto_cliente;
        # 600s: cubre dos casos que ya superaban los 120s originales -
        # reindexar la documentacion del Asistente de IA (llamada real a
        # Jina por fragmento, ~200 con el corpus actual, con su limite de
        # velocidad de 100/min mas reintentos ante un 429/503; visto en vivo,
        # una VM de pruebas) y aplicar una ACL de archivo de millones de dominios
        # (squid -k parse/reconfigure tarda en cargarla, ver
        # runtime/native_runtime.py). Con un timeout corto, nginx cortaba la
        # conexion a mitad de camino sin ningun error visible -la peticion
        # del navegador simplemente se interrumpia- mientras el backend
        # seguia trabajando de fondo.
        proxy_read_timeout 600s;
    }

    location /assets/ {
        # nginx NO hereda los add_header del server en una location que declara el suyo:
        # se repiten aqui, o la SPA saldria sin CSP ni X-Frame-Options.
        add_header X-Frame-Options "DENY" always;
        add_header X-Content-Type-Options "nosniff" always;
        add_header Referrer-Policy "same-origin" always;
        add_header Permissions-Policy "camera=(), microphone=(), geolocation=(), payment=()" always;
        add_header Content-Security-Policy "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'" always;
        add_header Cache-Control "public, max-age=31536000, immutable" always;
        try_files \$uri =404;
    }

    location = /index.html {
        # nginx NO hereda los add_header del server en una location que declara el suyo:
        # se repiten aqui, o la SPA saldria sin CSP ni X-Frame-Options.
        add_header X-Frame-Options "DENY" always;
        add_header X-Content-Type-Options "nosniff" always;
        add_header Referrer-Policy "same-origin" always;
        add_header Permissions-Policy "camera=(), microphone=(), geolocation=(), payment=()" always;
        add_header Content-Security-Policy "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'" always;
        add_header Cache-Control "no-cache, must-revalidate" always;
        try_files \$uri =404;
    }

    location / {
        # nginx NO hereda los add_header del server en una location que declara el suyo:
        # se repiten aqui, o la SPA saldria sin CSP ni X-Frame-Options.
        add_header X-Frame-Options "DENY" always;
        add_header X-Content-Type-Options "nosniff" always;
        add_header Referrer-Policy "same-origin" always;
        add_header Permissions-Policy "camera=(), microphone=(), geolocation=(), payment=()" always;
        add_header Content-Security-Policy "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'" always;
        add_header Cache-Control "no-cache, must-revalidate" always;
        try_files \$uri \$uri/ /index.html;
    }
}
EOF
ln -sf /etc/nginx/sites-available/squidmanager /etc/nginx/sites-enabled/squidmanager
nginx -t >/dev/null 2>&1 || fail "La configuracion de nginx no es valida."
ok "nginx configurado en el puerto ${WEB_PORT} (HTTPS en ${WEB_TLS_PORT})"

# nginx necesita atravesar el directorio para servir los estaticos.
chmod 755 "$INSTALL_DIR" "$INSTALL_DIR/frontend"

# ============================================
# 10. Arranque
# ============================================
paso "10. Arrancando los servicios"

systemctl daemon-reload

# "enable --now" solo garantiza que el servicio termine activo -si ya lo
# estaba, no hace nada-, no que este corriendo el codigo que acaba de
# quedar en disco. En una instalacion nueva da igual (no hay nada corriendo
# todavia), pero en un upgrade es el bug real: el codigo se actualiza pero
# el proceso viejo sigue en pie, sirviendo la version y las migraciones de
# ANTES, sin ningun error que lo delate -confirmado en vivo en
# una VM de pruebas, 2026-09-08, con upgrade-nativo.sh-. "restart" fuerza el
# reinicio siempre, y en un servicio que todavia no existe equivale a
# arrancarlo, asi que sirve igual para instalacion nueva y upgrade.
systemctl enable squid >/dev/null 2>&1 || true
systemctl restart squid >/dev/null 2>&1 || warn "Squid no arranco; revisa: journalctl -u squid"
systemctl enable squidmanager >/dev/null 2>&1 || true
systemctl restart squidmanager >/dev/null 2>&1 || warn "El panel no arranco; revisa: journalctl -u squidmanager"
systemctl reload-or-restart nginx

sleep 5

FALLOS=0

# Primero se espera a que el backend sustituya el arranque provisional por la
# configuracion definitiva. Importa el orden: esa configuracion lleva SSL Bump,
# asi que se aplica REINICIANDO Squid, y comprobar los servicios antes pillaba
# a Squid a medio arrancar y avisaba de que estaba caido sin estarlo.
#
# El arranque provisional solo permite localhost. Si se quedara ahi, el proxy no
# serviria a nadie y el sintoma —"no navego"— no apuntaria a ninguna parte.
AUTENTICA=0
for _ in $(seq 1 30); do
    if grep -q "^auth_param" /etc/squid/squid.conf 2>/dev/null; then
        AUTENTICA=1
        break
    fi
    sleep 3
done

for s in postgresql squid squidmanager nginx; do
    # Margen amplio a proposito: aplicar la configuracion definitiva reinicia
    # Squid, y pararlo tarda lo que diga shutdown_lifetime (30 s por defecto),
    # asi que un reinicio completo son treinta y pico segundos en los que el
    # servicio no esta activo sin que pase nada malo.
    ACTIVO=0
    for _ in $(seq 1 60); do
        if systemctl is-active --quiet "$s"; then
            ACTIVO=1
            break
        fi
        sleep 2
    done
    if [ "$ACTIVO" = "1" ]; then
        ok "$s: activo"
    else
        warn "$s: NO activo"
        FALLOS=$((FALLOS + 1))
    fi
done

if [ "$AUTENTICA" = "1" ]; then
    ok "Proxy con autenticacion activa"
else
    warn "El proxy sigue con la configuracion de arranque (solo localhost)."
    warn "Entra al panel y pulsa «Aplicar cambios» para activarlo."
    FALLOS=$((FALLOS + 1))
fi

# Se comprueban las dos capas por separado: si solo respondiera una, el
# sintoma en el navegador seria el mismo (un panel en blanco) y la causa muy
# distinta.
if curl -fsS -m 10 "http://127.0.0.1:${API_PORT}/health" >/dev/null 2>&1; then
    ok "La API responde en el puerto ${API_PORT}"
    # El administrador ya existe: la contrasena inicial no se queda escrita en el .env (auditoria 2026-12-24, SEC-3).
    sed -i '/^ADMIN_INITIAL_PASSWORD=/d' "$INSTALL_DIR/.env"
else
    warn "La API no responde; revisa: journalctl -u squidmanager -n 50"
    FALLOS=$((FALLOS + 1))
fi

if curl -fsS -m 10 -o /dev/null "http://127.0.0.1:${WEB_PORT}/"; then
    ok "El panel responde en el puerto ${WEB_PORT}"
else
    warn "El panel no responde; revisa: nginx -t && journalctl -u nginx -n 50"
    FALLOS=$((FALLOS + 1))
fi

IP="$(hostname -I 2>/dev/null | awk '{print $1}')"

echo
echo "================================================"
if [ "${ES_ACTUALIZACION:-0}" = "1" ]; then
    if [ "$FALLOS" -eq 0 ]; then
        echo -e "${GREEN} SquidManager actualizado (modo nativo, sin Docker)${NC}"
    else
        echo -e "${YELLOW} SquidManager actualizado con $FALLOS aviso(s)${NC}"
    fi
    echo "================================================"
    echo
    echo "  Panel:    https://${IP:-127.0.0.1}:${WEB_TLS_PORT}  (o http://${IP:-127.0.0.1}:${WEB_PORT})"
    echo "  Tu configuracion (usuarios, ACLs, reglas, contraseñas) se conservo"
    echo "  tal cual. La clave de 'admin' sigue siendo la que ya tenias -la"
    echo "  linea de abajo es solo el valor por defecto para una instalacion"
    echo "  nueva, no aplica aca-."
    echo
    echo "  Servicios:  systemctl status squid squidmanager nginx"
    echo "  Registros:  journalctl -u squidmanager -f"
    echo "  Ajustes:    ${INSTALL_DIR}/.env"
    echo
else
    if [ "$FALLOS" -eq 0 ]; then
        echo -e "${GREEN} SquidManager instalado (modo nativo, sin Docker)${NC}"
    else
        echo -e "${YELLOW} SquidManager instalado con $FALLOS aviso(s)${NC}"
    fi
    echo "================================================"
    echo
    echo "  Panel:    https://${IP:-127.0.0.1}:${WEB_TLS_PORT}  (o http://${IP:-127.0.0.1}:${WEB_PORT})"
    echo "  Proxy:    ${IP:-127.0.0.1}:${PROXY_PORT}"
    echo "  Usuario:  admin"
    if [ "$_REINSTALACION" = "1" ]; then
        # Tras la primera instalacion el .env ya no guarda la inicial (SEC-3): se entra con la que ya se tenia.
        echo "  Clave:    la que ya tenias (si la perdiste: sudo ${INSTALL_DIR}/reset-admin-password.sh admin)"
        echo
    else
        echo "  Clave:    ${ADMIN_INITIAL_PASSWORD}"
        echo
        echo "  Se te pedira cambiarla en el primer acceso."
    fi
    echo
    echo "  El proxy EXIGE usuario y contrasena, y todavia no hay ninguno:"
    echo "  hasta que crees el primero en el panel (Usuarios > Nuevo usuario)"
    echo "  no navegara nadie. Es a proposito: recien instalado no queda"
    echo "  abierto a la red."
    echo
    echo "  Servicios:  systemctl status squid squidmanager nginx"
    echo "  Registros:  journalctl -u squidmanager -f"
    echo "  Ajustes:    ${INSTALL_DIR}/.env"
    echo
fi
