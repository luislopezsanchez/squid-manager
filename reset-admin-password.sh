#!/bin/bash
# Última red de seguridad si se pierde el acceso web a SquidManager -mismo
# rol que `pihole -a -p` en Pi-hole-: resetea la contraseña de un admin sin
# necesitar la actual, corriendo directo en el servidor. Quien puede
# ejecutar esto ya tiene acceso a la máquina (SSH/consola), así que no es
# un agujero de seguridad nuevo -es exactamente el mismo nivel de acceso
# que ya hacía falta para tocar la base de datos a mano-.
#
# Uso:
#   ./reset-admin-password.sh                    # resetea "admin", genera contraseña
#   ./reset-admin-password.sh otro_usuario        # resetea otro admin, genera contraseña
#   ./reset-admin-password.sh admin "Clave123!"   # fija una contraseña elegida
#
# Autodetecta Docker vs nativo por DEPLOY_MODE del .env, igual que
# backup-database.sh y restore-database.sh -mismo patrón, para no sumar
# una tercera forma de resolver esto en el proyecto.
set -euo pipefail

PROJECT_DIR="${PROJECT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
cd "$PROJECT_DIR"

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

DEPLOY_MODE="${DEPLOY_MODE:-docker}"

if [ "$DEPLOY_MODE" = "native" ]; then
    # Mismo motivo que purge_audit_log.py: DATABASE_URL no tiene valor por
    # defecto, systemd se lo inyecta al backend pero invocar esto a mano no
    # lo hereda -por eso el `source .env` de arriba es imprescindible aquí,
    # no algo que se podría saltear en este modo-.
    if [ "$(id -u)" -ne 0 ]; then
        echo "Este script necesita root en instalación nativa (lee/escribe la base de datos directamente)." >&2
        echo "Probá: sudo ./reset-admin-password.sh $*" >&2
        exit 1
    fi
    PY="$PROJECT_DIR/backend/.venv/bin/python3"
    [ -x "$PY" ] || PY="python3"
    # El backend necesita DATABASE_URL, SECRET_KEY, DATA_KEY...: se le pasan SOLO al proceso de Python (nunca al
    # shell) y sin las variables que cambian que se ejecuta o se carga (PATH, LD_*, PYTHON*, BASH_ENV...). La lista
    # blanca de cargar_env_seguro no alcanzaba: sin DATABASE_URL este modo fallaba siempre.
    VARS_APP=()
    while IFS= read -r linea || [ -n "$linea" ]; do
        [[ "$linea" =~ ^[[:space:]]*(export[[:space:]]+)?([A-Z][A-Z0-9_]*)=(.*)$ ]] || continue
        clave="${BASH_REMATCH[2]}"; valor="${BASH_REMATCH[3]}"
        [[ "$clave" =~ ^(PATH|LD_.*|PYTHON.*|BASH_ENV|ENV|IFS|HOME|SHELL|SHELLOPTS|PS4|SSL_CERT_.*|REQUESTS_CA_BUNDLE)$ ]] && continue
        if [[ "$valor" =~ ^\"(.*)\"[[:space:]]*$ ]] || [[ "$valor" =~ ^\'(.*)\'[[:space:]]*$ ]]; then valor="${BASH_REMATCH[1]}"; fi
        VARS_APP+=("$clave=$valor")
    done < "$PROJECT_DIR/.env"
    (cd "$PROJECT_DIR/backend" && env "${VARS_APP[@]}" "$PY" -m scripts.reset_admin_password "$@")
else
    # docker exec hereda las variables de entorno del contenedor -no hace
    # falta repetir el `source .env` de arriba, ver purge_audit_log.py-.
    docker exec squidmgr-backend python -m scripts.reset_admin_password "$@"
fi
