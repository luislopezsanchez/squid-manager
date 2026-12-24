#!/bin/bash
# Restaura un backup creado por backup-database.sh. Complementario a
# propósito: un backup nunca restaurado no es un backup.
#
# Uso: ./restore-database.sh backups/squidmanager_20260908_120000.sql.gz
#
# ADVERTENCIA: reemplaza la base de datos actual por completo. No pide
# confirmación aparte -quien lo ejecuta ya sabe lo que está haciendo, este
# no es un comando que se dispare por accidente desde el panel-, pero deja
# bien claro en la salida qué va a hacer antes de tocar nada.
set -euo pipefail

ARCHIVO="${1:-}"
if [ -z "$ARCHIVO" ] || [ ! -f "$ARCHIVO" ]; then
    echo "Uso: $0 <archivo .sql.gz de backup>" >&2
    echo "Ejemplo: $0 backups/squidmanager_20260908_120000.sql.gz" >&2
    exit 1
fi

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
DB_NAME="${DB_NAME:-squidmanager}"
DB_USER="${DB_USER:-squid}"

echo "Restaurando '$ARCHIVO' sobre la base '$DB_NAME' (modo $DEPLOY_MODE)."
echo "Esto REEMPLAZA todo lo que haya ahora en esa base. Ctrl+C en los"
echo "próximos 5 segundos para cancelar."
sleep 5

# Auditoría 2026-12-24 (DAT-4): un volcado truncado o con errores no debe dejar la base a medias. Se comprueba el
# archivo entero antes de tocar nada, y psql lo aplica en UNA transacción que se deshace al primer error. El backend
# se para mientras tanto (que no escriba sobre una base a medio restaurar) y se vuelve a arrancar al final, haya ido
# bien o no.
gunzip -t "$ARCHIVO" || { echo "ERROR: '$ARCHIVO' está dañado o incompleto; no se toca la base." >&2; exit 1; }
if [ "$DEPLOY_MODE" = "native" ]; then
    systemctl stop squidmanager
    trap 'systemctl start squidmanager' EXIT
    gunzip -c "$ARCHIVO" | sudo -u postgres psql -q -v ON_ERROR_STOP=1 --single-transaction -d "$DB_NAME" >/dev/null
else
    docker stop squidmgr-backend >/dev/null
    trap 'docker start squidmgr-backend >/dev/null' EXIT
    gunzip -c "$ARCHIVO" | docker exec -i squidmgr-db psql -q -v ON_ERROR_STOP=1 --single-transaction -U "$DB_USER" -d "$DB_NAME" >/dev/null
fi
echo "Restauración terminada; el backend vuelve a arrancar con la base restaurada."
