#!/bin/bash
# Actualiza una instalacion nativa (sin Docker) de SquidManager: backup
# previo de la base de datos, trae el codigo nuevo de forma segura, y
# vuelve a correr install-nativo.sh -que es quien sabe instalar pgvector,
# reparar sudoers/systemd/cron y reiniciar el servicio si hace falta- ya
# sobre el checkout recien actualizado.
#
# Por que un script aparte y no basta con re-correr install-nativo.sh
# directamente (que ya es seguro de re-ejecutar sobre una instalacion que
# existe, ver docs/actualizacion.md): install-nativo.sh hace git
# checkout/fetch/reset SOBRE SI MISMO como parte de la actualizacion. Si la
# version ya instalada difiere de la version destino en la logica del
# propio script -exactamente lo que paso al probar main -> pruebas en
# vivo, porque esta seccion de install-nativo.sh cambio entre una y otra-,
# bash sigue ejecutando en memoria el codigo VIEJO durante el resto de la
# corrida mientras los archivos de disco -el propio script incluido- ya
# cambiaron por debajo. Consecuencia real, observada en una VM de pruebas
# (2026-09-08): el aviso de "actualizado" nunca aparecio (se vio el de
# instalacion nueva), pgvector no se instalo, y el servicio nunca se
# reinicio de verdad -"systemctl enable --now" no hace nada si el servicio
# ya esta activo-: el backend siguio corriendo el codigo y las migraciones
# de ANTES del upgrade, sin ningun error visible que lo delatara.
# Corriendolo una segunda vez, ya con la version nueva instalada de punta a
# punta y sin salto de version del propio script por medio, todo funciono
# como se espera -asi se aislo que el bug era ese, y no otro-.
#
# Este script SI puede sufrir el mismo problema que install-nativo.sh -vive
# dentro de INSTALL_DIR igual que el, y el "git reset --hard" de aqui abajo
# lo sobrescribe en disco a el tambien si upgrade-nativo.sh cambio entre la
# version instalada y la destino-. La suposicion original ("es corto, no
# pasa nada") no es segura: probado de forma aislada, sobrescribir un script
# a mitad de su propia ejecucion puede directamente CORTAR el resto de la
# corrida sin ningun error, no solo dejarlo con logica vieja. Por eso, igual
# que install-nativo.sh e upgrade-docker.sh, se relanza como proceso nuevo
# (nunca "source") justo despues del reset, antes de invocar install-nativo.sh:
# esta corrida SI se relanza una vez, no de por vida por "diseno".
#
# Aun asi, el paso final de este script vuelve a comprobar el commit que
# /health reporta de verdad, y reintenta un reinicio si no coincide: en
# pruebas repetidas (con y sin INSTALL_DIR por defecto) el primer reinicio
# de install-nativo.sh, dentro de la misma corrida, a veces seguia
# sirviendo el commit anterior un rato -sin __pycache__ de por medio, ya
# descartado como causa- y un reinicio posterior, ya fuera del script,
# siempre mostro el commit correcto. No se pudo aislar la causa exacta con
# certeza suficiente para explicarla aca; verificar y reintentar es lo
# unico honesto de hacer sin esa certeza.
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

# Defensivo, independiente de quien invoque este script: git (2.35.2+)
# aborta CUALQUIER operacion con "fatal: $HOME not set" si la variable esta
# directamente ausente del entorno (no alcanza con que este vacia), porque
# necesita ubicar el .gitconfig del usuario incluso para decidir si el
# repositorio es "de confianza". Una unidad transient de systemd-run no
# hereda ni fija HOME por si sola -a diferencia de un shell de login-, asi
# que quien lanza esto (autoupdate-check.sh, hoy) tiene que acordarse de
# pasarlo explicito para que no vuelva a pasar (bug real, visto en vivo:
# "fatal: $HOME not set" en el primer git de mas abajo, con el proceso
# muriendo antes de tocar nada). Fijarlo tambien aca, sin pisar uno ya
# presente, hace que este script no dependa de que ESE detalle este bien en
# el lanzador de turno -sea el de hoy o uno que se agregue el dia de
# mañana-. Este script siempre corre como root (ver el chequeo de mas
# abajo), asi que /root es el HOME correcto sin ninguna ambiguedad.
export HOME="${HOME:-/root}"

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; BLUE='\033[0;34m'; NC='\033[0m'
info()  { echo -e "${BLUE}[INFO]${NC} $1"; }
ok()    { echo -e "${GREEN}[OK]${NC} $1"; }
warn()  { echo -e "${YELLOW}[AVISO]${NC} $1"; }
fail()  { echo -e "${RED}[ERROR]${NC} $1"; exit 1; }
paso()  { echo; echo -e "${BLUE}=== $1 ===${NC}"; }

# Mismo criterio que upgrade-docker.sh con PROJECT_DIR: si no se pasa
# INSTALL_DIR explicito por variable de entorno, se usa el directorio donde
# vive ESTE script -no una ruta fija-. No todas las instalaciones estan en
# /opt/squid-manager: la forma documentada de correr esto (bajar el script
# dentro del directorio de la instalacion y `sudo bash upgrade-nativo.sh`
# ahi) hace que el directorio del script sea siempre la ruta correcta. El
# chequeo de mas abajo ($INSTALL_DIR/.git) aborta con un mensaje claro si
# aun asi no es un checkout de SquidManager.
INSTALL_DIR="${INSTALL_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
# Sin BRANCH explicito se sigue la rama que este checkout ya tiene (no "main" a ciegas): correr el
# script a mano en una instalacion que sigue otra rama la devolvia a main, con codigo viejo
# sobre una base de datos ya migrada.
BRANCH="${BRANCH:-$(git -C "$INSTALL_DIR" branch --show-current 2>/dev/null || true)}"
BRANCH="${BRANCH:-main}"

[ -d "$INSTALL_DIR/.git" ] || fail "No hay una instalacion de SquidManager en $INSTALL_DIR (o no es un checkout git). Corre este script desde el directorio donde esta instalado SquidManager, o pasa la ruta con INSTALL_DIR=/tu/ruta. Para instalar desde cero usa install-nativo.sh, no este script."
[ -x "$INSTALL_DIR/install-nativo.sh" ] || fail "$INSTALL_DIR/install-nativo.sh no existe o no es ejecutable; no se puede completar la actualizacion."

# Comprobacion de modo ANTES de tocar nada (backup, git reset): el path
# /opt/squid-manager es el default de LOS DOS modos, asi que correr el que
# no toca es un error facil. Simetrico a la comprobacion de upgrade-docker.sh.
_MODO="$(sed -n 's/^DEPLOY_MODE=//p' "$INSTALL_DIR/.env" 2>/dev/null | head -1 | tr -d '[:space:]' | tr 'A-Z' 'a-z')"
if [ "$_MODO" = "docker" ]; then
    fail "El .env dice DEPLOY_MODE=docker: esta es una instalacion con Docker. Usa upgrade-docker.sh, no este script."
fi
if command -v docker >/dev/null 2>&1 && docker ps --format '{{.Names}}' 2>/dev/null | grep '^squidmgr-' >/dev/null; then
    fail "Hay contenedores 'squidmgr-*' corriendo: esto parece una instalacion con Docker. Usa upgrade-docker.sh (para en su caso con 'docker compose down' si esta convirtiendo a nativo)."
fi
command -v systemctl >/dev/null 2>&1 || fail "No hay 'systemctl': una instalacion nativa se gobierna con systemd. Revisa que sea el modo correcto."

# --- Blindaje contra corte de SSH --------------------------------------------
# La recompilacion de Squid (install-nativo.sh, paso de build) tarda 10+ min.
# Corrido como `ssh host "bash upgrade-nativo.sh"`, si la conexion se cae el
# script recibe SIGHUP y muere a mitad: git YA actualizado, install-nativo.sh
# a medio correr -paquetes puestos, migraciones quiza aplicadas, servicio
# NO reiniciado o reiniciado sobre un build incompleto-. El checkout en disco
# queda por delante de lo que corre y sin una senal clara de que fallo. Caso
# real: un upgrade Docker en produccion quedo asi, y en una VM de prueba el
# script murio con "Remote side unexpectedly closed network connection".
# Para evitarlo el script se re-lanza desligado de la terminal (setsid,
# salida a un log) y esta primera invocacion sale enseguida diciendo como
# seguirlo. Opt-out: SQUIDMGR_UPGRADE_FOREGROUND=1 (util en tmux/screen o en
# consola local, donde no hay riesgo de corte).
#
# Excepcion, ademas: $INVOCATION_ID (systemd la fija SIEMPRE para un
# proceso que arranca como unidad -services y systemd-run, no solo
# sesiones interactivas-). Cuando quien nos invoca es autoupdate-check.sh
# via `systemd-run --collect --unit=squidmanager-autoupdate-run`, YA
# estamos corriendo desatados de cualquier sesion SSH -es la razon de ser
# de ese systemd-run-, asi que setsid no hace falta; peor, activamente
# rompe las cosas: separa la sesion pero NO saca al proceso del cgroup de
# la unidad, y en cuanto este primer proceso sale con "exit 0" systemd da
# la unidad por terminada y mata TODO el cgroup (KillMode=control-group,
# el default) -incluido el hijo recien desprendido, casi siempre antes de
# que llegue a escribir una sola linea de log-. autoupdate-check.sh, que
# vigila la unidad con `systemctl is-active` para saber cuando termino de
# verdad, la ve inactiva de inmediato y asume que ya aplico -escribiendo
# apply.status "ok" sin que la actualizacion real haya corrido ni un
# segundo-. Bug real, visto en vivo: el commit instalado nunca cambiaba
# pese a que el panel avisaba "actualizacion aplicada".
if [ -z "${SQUIDMGR_UPGRADE_DETACHED:-}" ] && [ -z "${SQUIDMGR_UPGRADE_FOREGROUND:-}" ] \
        && [ -z "${INVOCATION_ID:-}" ] && command -v setsid >/dev/null 2>&1; then
    _LOG="$INSTALL_DIR/upgrade-nativo-$(date +%Y%m%d_%H%M%S).log"
    echo "La actualizacion corre en SEGUNDO PLANO para sobrevivir a un corte de SSH."
    echo "  Log:    $_LOG"
    echo "  Seguir: tail -f \"$_LOG\""
    echo "  Al terminar, el log dice si quedo OK. Primer plano: SQUIDMGR_UPGRADE_FOREGROUND=1 sudo -E bash \"$0\""
    SQUIDMGR_UPGRADE_DETACHED=1 setsid bash "$0" "$@" >"$_LOG" 2>&1 </dev/null &
    echo "  PID:    $!"
    exit 0
fi
# ---------------------------------------------------------------------------

cd "$INSTALL_DIR"

# --- Resultado para autoupdate-check.sh ---------------------------------------
# Quien lanza este script desde el panel (autoupdate-check.sh, via
# systemd-run --collect) necesita saber si termino bien o mal. Leerlo de la
# unidad transient NO sirve: --collect la descarga apenas termina, y
# `systemctl show` sobre una unidad ya descargada responde un stub con
# Result=success / ExecMainStatus=0 haya pasado lo que haya pasado -verificado
# en Ubuntu 24.04 / systemd 255 con una unidad que salia con codigo 3-, asi
# que todo upgrade se reportaba como "ok", incluso los que abortaban a mitad
# (auditoria 2026-09-14, hallazgo 10-001). El resultado lo escribe entonces
# quien lo conoce: este script, en un archivo que autoupdate-check.sh lee y
# consume. El trap de EXIT cubre tambien los cortes inesperados (set -e,
# fail, señal): salvo que la ultima linea de este script haya marcado "ok",
# cualquier salida se registra como error. Se escribe solo si lo pidio
# autoupdate-check.sh (SQUIDMGR_RESULT_FILE), para no dejar archivos sueltos
# en una corrida manual.
_RESULTADO_UPGRADE="error"
_escribir_resultado_upgrade() {
    [ -n "${SQUIDMGR_RESULT_FILE:-}" ] || return 0
    printf '%s %s
' "$_RESULTADO_UPGRADE" "$(git -C "$INSTALL_DIR" rev-parse --short HEAD 2>/dev/null || echo "")"         > "$SQUIDMGR_RESULT_FILE.tmp" && mv -f "$SQUIDMGR_RESULT_FILE.tmp" "$SQUIDMGR_RESULT_FILE"
}
trap _escribir_resultado_upgrade EXIT
# ---------------------------------------------------------------------------

paso "1. Backup antes de actualizar"
if [ -n "${SQUIDMGR_UPGRADE_REEXEC:-}" ]; then
    # Segunda pasada (ver el relanzamiento tras el git reset, mas abajo): el
    # backup ya se hizo en la primera, hace segundos. Repetirlo duplicaba el
    # tiempo y los archivos en backups/ en cada upgrade.
    ok "Backup ya realizado en la primera pasada de este mismo upgrade."
elif [ -x "$INSTALL_DIR/backup-database.sh" ]; then
    # Sin copia no se actualiza (auditoria 2026-12-24, DAT-4): si la migracion falla no habria a donde volver.
    "$INSTALL_DIR/backup-database.sh" || fail "El backup de la base fallo; no se actualiza. Revisa el motivo (espacio en disco, PostgreSQL) y vuelve a intentarlo."
else
    warn "No se encontro backup-database.sh; se continua sin backup previo."
fi

paso "2. Trayendo el codigo nuevo (rama $BRANCH)"
# git 2.35.2+ se niega a operar sobre un repo cuyo dueno no es quien corre
# git ("detected dubious ownership"). Pasa cuando el checkout lo hizo un
# usuario de despliegue (o el propio APP_USER) y este script se corre como
# root, o al reves. Se declara el directorio como confiable antes de tocar
# nada. --system (no --global), igual que install-nativo.sh: dejarlo en
# /etc/gitconfig en vez de en el .gitconfig del usuario que invoca evita
# depender de HOME para ESTA operacion puntual -por mas que ya se defienda
# arriba, no vale la pena que dos mecanismos independientes tengan que
# funcionar bien para que esto no rompa-, y de paso es la MISMA linea que
# ya corre install-nativo.sh al final de este mismo flujo (paso 3): la
# segunda invocacion es un no-op idempotente, no una config duplicada o en
# conflicto. Idempotente tambien en si misma: solo se agrega si no estaba.
git config --system --get-all safe.directory 2>/dev/null | grep -xF "$INSTALL_DIR" >/dev/null \
    || git config --system --add safe.directory "$INSTALL_DIR"

# Mismo mecanismo, y el mismo bug real de fondo, que en upgrade-docker.sh:
# `git checkout` se niega a cambiar de rama si eso pisaria una modificacion
# local -aunque el `reset --hard` de abajo la fuera a descartar de todas
# formas-, y sin descartarla ANTES el script entero aborta. `git clean -fd`
# respeta .gitignore: no toca `.env` ni nada gitignored.
git checkout --quiet -- . 2>/dev/null || true
git clean -fdq
git fetch --all --quiet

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
    RAMAS_DISPONIBLES="$(git branch -r | grep -v -- '->' | sed 's#origin/##' | tr -d ' ' | tr '\n' ' ')"
    fail "La rama '$BRANCH' no existe en el repositorio remoto. Ramas disponibles: $RAMAS_DISPONIBLES. Si no elegiste esta rama a proposito, probablemente quedo la variable BRANCH exportada de antes (revisa con 'echo \$BRANCH' y con 'unset BRANCH', o el .bashrc/.profile de este usuario). Para forzar la rama correcta: sudo BRANCH=main bash upgrade-nativo.sh"
fi

git checkout --quiet "$BRANCH"
# Auditoria 2026-12-24 (SUP-1): la actualizacion aprobada en el panel aplica EXACTAMENTE el commit que se
# ofrecio (TARGET_COMMIT), no lo que haya en la rama al momento de aplicar, y ese commit tiene que estar
# publicado en la rama. Sin TARGET_COMMIT (invocacion a mano) se sigue la punta de la rama, como siempre.
DESTINO="origin/$BRANCH"
if [ -n "${TARGET_COMMIT:-}" ]; then
    if ! [[ "$TARGET_COMMIT" =~ ^[0-9a-f]{40}$ ]] || ! git merge-base --is-ancestor "$TARGET_COMMIT" "origin/$BRANCH" 2>/dev/null; then
        fail "El commit aprobado ($TARGET_COMMIT) no pertenece a origin/$BRANCH; no se actualiza."
    fi
    DESTINO="$TARGET_COMMIT"
fi
_ANTERIOR="$(git rev-parse HEAD)"
git reset --hard --quiet "$DESTINO"
if [ "$_ANTERIOR" != "$(git rev-parse HEAD)" ]; then
    # Auditoria 2026-12-24 (DAT-4): para volver atras basta con el commit anterior (es antecesor de la rama) y la
    # copia de la base que se acaba de hacer.
    echo "$_ANTERIOR" > "$INSTALL_DIR/.commit_anterior"
    echo "Version anterior: $_ANTERIOR. Para volver: TARGET_COMMIT=$_ANTERIOR bash upgrade-nativo.sh, y restore-database.sh con la copia de backups/."
fi

# Ver el comentario largo al principio del archivo: el reset de arriba
# puede haber sobrescrito ESTE MISMO script en disco. Relanzar como
# proceso nuevo antes de seguir (purgar pycache, invocar install-nativo.sh,
# verificar) para no arriesgarse a que bash siga con lo que ya tenia
# cargado en memoria. SQUIDMGR_UPGRADE_REEXEC corta la recursion.
if [ -z "${SQUIDMGR_UPGRADE_REEXEC:-}" ]; then
    echo "Continuando con el codigo ya actualizado (proceso nuevo)..."
    export SQUIDMGR_UPGRADE_REEXEC=1
    export INSTALL_DIR BRANCH
    # `exec` no dispara el trap de EXIT (no hay salida, se reemplaza el
    # proceso); se quita igual, explicitamente, para que quede claro que el
    # resultado lo escribe la segunda pasada y no esta.
    trap - EXIT
    exec bash "$INSTALL_DIR/upgrade-nativo.sh"
fi

# __pycache__ esta en .gitignore, asi que "git clean -fd" (que respeta el
# .gitignore a proposito, para no llevarse .env ni node_modules/) nunca lo
# toca. Un .pyc viejo ahi puede quedar sirviendo al proceso reiniciado con
# codigo de ANTES del upgrade -visto en pruebas repetidas sobre el mismo
# checkout en una VM de pruebas-. Encontrar la causa exacta de cuando pasa no
# vale lo que cuesta: borrarlo es gratis y siempre correcto, porque Python
# lo regenera solo en el primer import.
find "$INSTALL_DIR/backend" -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true

ok "Codigo actualizado a $(git log --oneline -1)"

paso "3. Aplicando la actualizacion"
info "De aqui en mas continua install-nativo.sh de la version nueva (paquetes, pgvector, permisos, migraciones, reinicio de servicios)."
# INSTALL_DIR y BRANCH se pasan explicitos para que el comportamiento no
# dependa de que el entorno los tenga ya exportados -por ejemplo si este
# script se invoco con `sudo` sin `-E`-. install-nativo.sh vuelve a hacer
# su propio fetch/checkout/reset sobre el mismo commit al que ya lo
# dejamos: es un no-op (ya esta todo al dia), no un problema.
# shellcheck disable=SC2097,SC2098  # misma variable a los dos lados: exportar y usar el mismo valor
INSTALL_DIR="$INSTALL_DIR" BRANCH="$BRANCH" bash "$INSTALL_DIR/install-nativo.sh"

paso "4. Confirmando que el servicio quedo sirviendo el codigo nuevo"
# install-nativo.sh ya reinicia squidmanager (paso 10) y verifica que
# responda, pero eso solo confirma que ALGO responde en /health -no que sea
# el commit que se acaba de dejar en el checkout-. Visto en vivo mas de una
# vez, en mas de un checkout, con __pycache__ ya descartado como causa: el
# primer reinicio dentro de la misma corrida puede quedar sirviendo todavia
# el commit anterior un rato -no se pudo aislar la causa exacta con
# certeza, asi que en vez de dar el upgrade por bueno a ciegas, se verifica
# y se reintenta una vez si hace falta, que es lo unico honesto de hacer
# sin esa certeza-. Un restart mas tarde, ya fuera del script, siempre
# mostro el commit correcto.
if [ -f "$INSTALL_DIR/.env" ]; then
    WEB_PORT="$(grep -m1 '^WEB_PORT=' "$INSTALL_DIR/.env" 2>/dev/null | cut -d= -f2-)"
fi
WEB_PORT="${WEB_PORT:-3000}"

COMMIT_ESPERADO="$(git -C "$INSTALL_DIR" rev-parse --short HEAD)"
COMMIT_SERVIDO="$(curl -fsS -m 10 "http://127.0.0.1:${WEB_PORT}/health" 2>/dev/null | grep -oE '"commit":\s*"[^"]*"' | grep -oE '[0-9a-f]{7,}' || echo "")"

if [ "$COMMIT_SERVIDO" != "$COMMIT_ESPERADO" ]; then
    warn "El panel respondio con el commit '$COMMIT_SERVIDO', no '$COMMIT_ESPERADO'. Reintentando un reinicio."
    systemctl restart squidmanager
    sleep 5
    COMMIT_SERVIDO="$(curl -fsS -m 10 "http://127.0.0.1:${WEB_PORT}/health" 2>/dev/null | grep -oE '"commit":\s*"[^"]*"' | grep -oE '[0-9a-f]{7,}' || echo "")"
fi

echo
if [ "$COMMIT_SERVIDO" = "$COMMIT_ESPERADO" ]; then
    _RESULTADO_UPGRADE="ok"
    ok "El panel confirma que esta sirviendo $COMMIT_SERVIDO."
    echo
    echo "=================================================="
    echo " ACTUALIZACION COMPLETADA (rama $BRANCH, $COMMIT_ESPERADO)"
    echo "=================================================="
    echo " El navegador puede seguir mostrando la version anterior por cache:"
    echo " forza recarga (Ctrl+Shift+R) y volve a iniciar sesion."
else
    warn "El panel sigue reportando '$COMMIT_SERVIDO' en vez de '$COMMIT_ESPERADO' despues de reintentar. Revisa a mano: systemctl restart squidmanager && curl http://127.0.0.1:${WEB_PORT}/health"
    echo
    echo "=================================================="
    echo " LA ACTUALIZACION NO TERMINO BIEN"
    echo "=================================================="
    echo " Revisa: journalctl -u squidmanager -n 50"
    exit 1
fi
