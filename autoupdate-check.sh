#!/bin/bash
# Aplica una actualizacion de SquidManager si -y solo si- el panel dejo una
# aprobada y ya llego su hora. Corre como root (temporizador systemd cada
# minuto, y bajo demanda via la unica linea de sudoers que lo permite),
# nunca a partir de una peticion HTTP directa.
#
# Diseno deliberado, no accidental -leer antes de tocar-:
#
# - Este script NUNCA confia en quien lo invoco. Tanto si lo dispara el
#   temporizador como si lo dispara "sudo" desde el panel (boton "Actualizar
#   ahora"), hace exactamente la misma verificacion antes de actuar: ¿hay
#   algo aprobado en el archivo de estado, y ya llego la hora? El panel web
#   (usuario sin privilegios) puede ADELANTAR cuando este script se fija esa
#   condicion, pero jamas decirle que hacer -nunca lee un comando ni una
#   ruta del archivo de estado, solo un booleano y una fecha-.
#
# - La actualizacion real (upgrade-nativo.sh) se lanza como una unidad
#   systemd aparte ("systemd-run"), fuera del cgroup de este script y del
#   de squidmanager.service. Es imprescindible: la propia actualizacion
#   reinicia squidmanager.service, y si el proceso que la lanzo viviera
#   dentro de ese mismo servicio, se mataria a si mismo a mitad de camino.
#
# - Nunca se re-lee el mismo campo del JSON para decidir DOS VECES cosas
#   distintas en la misma corrida (evita condiciones de carrera entre "hay
#   que lanzarla" y "ya se lanzo"): cada corrida hace UNA sola cosa, o
#   revisa si la que esta en curso termino, o lanza una nueva -nunca las dos-.
#
# - Python (ya es dependencia obligatoria del proyecto) para leer/escribir
#   el JSON, nunca jq -no esta entre los paquetes que instala
#   install-nativo.sh, y no vale la pena sumarlo solo para esto-.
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

INSTALL_DIR="${INSTALL_DIR:-/opt/squid-manager}"
ESTADO="$INSTALL_DIR/backend/.update_state.json"
# Resultado que escribe upgrade-nativo.sh al terminar ("ok <commit>" o
# "error <commit>"). Es la unica fuente de verdad sobre como termino la
# actualizacion: la unidad transient de abajo se lanza con --collect, y una
# vez descargada `systemctl show` responde Result=success/ExecMainStatus=0
# sin importar como haya salido -verificado en systemd 255-, asi que leer el
# estado de la unidad reportaba "ok" siempre (auditoria 2026-09-14, 10-001).
RESULTADO="$INSTALL_DIR/backend/.update_result"
UNIDAD="squidmanager-autoupdate-run"
LOG_TAG="squidmanager-autoupdate"

log() { logger -t "$LOG_TAG" "$1"; }

# Latido: en CADA tic, antes de cualquier salida anticipada, se anota la hora en $INSTALL_DIR/backend/.update_heartbeat. El panel lo lee para saber
# si ESTE temporizador esta vivo: sin esto, "Actualizar ahora" deja una orden que nadie recoge y desde el panel no hay
# forma de verlo (un servidor desplegado a mano, sin install-nativo.sh ni upgrade-nativo.sh, nunca tuvo el temporizador). Si no se puede escribir,
# no pasa nada: nunca debe impedir aplicar una actualizacion.
LATIDO="$INSTALL_DIR/backend/.update_heartbeat"
{ date -u +%s > "$LATIDO.tmp" && chmod 644 "$LATIDO.tmp" && mv -f "$LATIDO.tmp" "$LATIDO"; } 2>/dev/null || true

[ -f "$ESTADO" ] || exit 0  # nada corrio nunca una comprobacion: nada que hacer

# Interprete del sistema, propiedad de root: NUNCA el .venv del panel. Ese venv es del usuario de la aplicacion y
# este script corre como root (temporizador y sudo): ejecutar su python3 le daria root a quien controle el panel
# (auditoria 2026-12-24, DEP-1). Solo se usa la biblioteca estandar (json).
PY="/usr/bin/python3"
[ -x "$PY" ] || PY="$(command -v python3)"

leer_campo() {
    # $1: ruta separada por puntos dentro del JSON (ej "apply.status")
    "$PY" -c "
import json, sys
with open('$ESTADO', encoding='utf-8') as f:
    datos = json.load(f)
val = datos
for parte in '$1'.split('.'):
    val = val.get(parte) if isinstance(val, dict) else None
    if val is None:
        break
print(val if val is not None else '')
"
}

escribir_apply() {
    # $1=status $2=commit(o vacio) $3=log_tail(o vacio)
    SM_STATUS="$1" SM_COMMIT="$2" SM_LOG="$3" "$PY" -c "
import json, os
from datetime import datetime, timezone

with open('$ESTADO', encoding='utf-8') as f:
    datos = json.load(f)

ahora = datetime.now(timezone.utc).replace(tzinfo=None).isoformat() + 'Z'
apply = datos.setdefault('apply', {})
status = os.environ['SM_STATUS']
if status == 'running':
    apply['status'] = 'running'
    apply['started_at'] = ahora
    apply['finished_at'] = None
    apply['commit'] = None
    apply['log_tail'] = None
else:
    apply['status'] = status
    apply['finished_at'] = ahora
    if os.environ['SM_COMMIT']:
        apply['commit'] = os.environ['SM_COMMIT']
    apply['log_tail'] = os.environ['SM_LOG']

tmp = '$ESTADO.tmp'
with open(tmp, 'w', encoding='utf-8') as f:
    json.dump(datos, f, ensure_ascii=False, indent=2)
    f.write('\n')
os.replace(tmp, '$ESTADO')
"
}

actualizar_check_tras_aplicar() {
    # $1=commit corto ya instalado (post-actualizacion). Sin esto, "check"
    # queda con el local_commit y update_available de ANTES de actualizar
    # -el usuario ve "hay una actualizacion disponible" indefinidamente,
    # hasta el proximo chequeo manual o el del hilo de 6hs-. Se compara
    # contra el remote_commit ya guardado en vez de asumir "ya no hay
    # actualizacion": si entre el ultimo chequeo y esta corrida aparecieron
    # commits nuevos en GitHub, update_available debe seguir en true.
    "$PY" -c "
import json, os
with open('$ESTADO', encoding='utf-8') as f:
    datos = json.load(f)
check = datos.setdefault('check', {})
nuevo_local = '$1'
check['local_commit'] = nuevo_local
remoto = check.get('remote_commit')
# Si el remoto guardado ya esta en la historia instalada (lo instalado esta igual o por delante), no hay nada que
# ofrecer: sin esto se ofrecia -y al aprobar se fijaba (SUP-1)- un commit ANTERIOR al recien instalado.
import subprocess
sha = check.get('remote_sha') or ''
ya = bool(sha) and subprocess.run(['git', '-C', '$INSTALL_DIR', 'merge-base', '--is-ancestor', sha, 'HEAD'],
                                  capture_output=True).returncode == 0
check['update_available'] = bool(remoto and nuevo_local and remoto != nuevo_local and not ya)
if not check['update_available']:
    check['commits'] = []
tmp = '$ESTADO.tmp'
with open(tmp, 'w', encoding='utf-8') as f:
    json.dump(datos, f, ensure_ascii=False, indent=2)
    f.write('\n')
os.replace(tmp, '$ESTADO')
"
}

consumir_request() {
    "$PY" -c "
import json, os
with open('$ESTADO', encoding='utf-8') as f:
    datos = json.load(f)
datos.setdefault('apply', {})['target_commit'] = (datos.get('request') or {}).get('commit')
datos['request'] = {'approved': False, 'scheduled_at': None, 'requested_by': None, 'requested_at': None}
tmp = '$ESTADO.tmp'
with open(tmp, 'w', encoding='utf-8') as f:
    json.dump(datos, f, ensure_ascii=False, indent=2)
    f.write('\n')
os.replace(tmp, '$ESTADO')
"
}

ESTADO_APPLY="$(leer_campo apply.status)"

# --- Caso 1: ya habia una actualizacion en curso -> ver si termino --------
if [ "$ESTADO_APPLY" = "running" ]; then
    ACTIVA="$(systemctl is-active "$UNIDAD" 2>/dev/null || true)"
    if [ "$ACTIVA" = "active" ] || [ "$ACTIVA" = "activating" ]; then
        exit 0  # sigue en curso, nada que hacer todavia
    fi

    # Ver la nota junto a RESULTADO: el codigo de salida se lee del archivo
    # que dejo upgrade-nativo.sh, nunca de la unidad. Sin archivo (el proceso
    # murio antes de poder escribirlo, o lo mato systemd) es un error: nunca
    # se asume exito por ausencia de evidencia.
    if [ -f "$RESULTADO" ]; then
        CODIGO="$(awk 'NR==1{print ($1=="ok") ? 0 : 1}' "$RESULTADO" 2>/dev/null || echo 1)"
        rm -f "$RESULTADO"
    else
        CODIGO="1"
        log "La actualizacion termino sin dejar resultado ($RESULTADO); se registra como error"
    fi
    # journalctl a veces mete una linea de ruido propia ("Failed to open
    # /run/systemd/transient/....service: No such file or directory") si la
    # unidad transient (--collect) ya se autolimpio para el momento en que
    # esto corre -no es parte del log real de la actualizacion, es un aviso
    # de journalctl sobre si misma-. Se descarta explicitamente.
    #
    # install-nativo.sh imprime con colores ANSI (piensa en una terminal
    # interactiva, no en un log que despues se muestra en el panel): sin
    # quitarlos, el navegador los muestra como caracteres sueltos en vez de
    # interpretarlos -visto en vivo-. ESC se arma con $'\033' porque sed no
    # siempre acepta \x1b tal cual en la expresion regular.
    ESC=$'\033'
    # "|| true" en el grep: con `set -o pipefail` activo (arriba), grep sale
    # con codigo 1 si no selecciona NINGUNA linea -no solo ante un error de
    # verdad, tambien cuando el filtrado deja todo afuera (ej. si
    # journalctl no devolvio nada mas que la linea de ruido que se
    # descarta)-. Sin este "|| true", ese codigo 1 mataba el pipeline
    # entero (y con el `set -e` de arriba, el script COMPLETO) antes de
    # llegar a escribir_apply, dejando apply.status pegado en "running"
    # para siempre. Bug real, mismo tipo de trampa que ya evita
    # leer_campo() con su propio "|| true" -esta linea se quedo afuera esa
    # vez-.
    COLA="$(journalctl -u "$UNIDAD" --no-pager -n 40 -o cat 2>/dev/null \
        | { grep -v 'Failed to open /run/systemd/transient' || true; } \
        | sed -E "s/${ESC}\[[0-9;]*m//g" \
        | tail -c 4000 | sed "s/'/ /g")"
    COMMIT_FINAL="$(git -C "$INSTALL_DIR" rev-parse --short HEAD 2>/dev/null || echo "")"

    if [ "$CODIGO" = "0" ]; then
        log "Actualizacion completada (commit $COMMIT_FINAL)"
        escribir_apply "ok" "$COMMIT_FINAL" "$COLA"
        actualizar_check_tras_aplicar "$COMMIT_FINAL"
    else
        log "Actualizacion fallo (codigo $CODIGO); ver journalctl -u $UNIDAD"
        escribir_apply "error" "$COMMIT_FINAL" "$COLA"
    fi
    exit 0
fi

# --- Caso 2: no hay nada en curso -> ¿hay algo aprobado y ya vencido? -----
APROBADO="$(leer_campo request.approved)"
[ "$APROBADO" = "True" ] || exit 0

PROGRAMADO="$(leer_campo request.scheduled_at)"
[ -n "$PROGRAMADO" ] || exit 0

AHORA_EPOCH="$(date -u +%s)"
PROGRAMADO_EPOCH="$(date -d "$PROGRAMADO" +%s 2>/dev/null || echo 0)"
[ "$PROGRAMADO_EPOCH" -gt 0 ] || exit 0
[ "$AHORA_EPOCH" -ge "$PROGRAMADO_EPOCH" ] || exit 0  # todavia no llega la hora

RAMA="$(git -C "$INSTALL_DIR" branch --show-current 2>/dev/null || echo main)"
[ -n "$RAMA" ] || RAMA="main"

log "Lanzando actualizacion aprobada (rama $RAMA)"
# Commit aprobado (SUP-1), antes de consumir la orden; solo un SHA completo.
COMMIT_OBJETIVO="$(leer_campo request.commit)"
[[ "$COMMIT_OBJETIVO" =~ ^[0-9a-f]{40}$ ]] || COMMIT_OBJETIVO=""
consumir_request
escribir_apply "running" "" ""
rm -f "$RESULTADO" "$RESULTADO.tmp"  # nunca leer un resultado de una corrida anterior

# --collect: la unidad se limpia sola una vez inactiva (no queda acumulando
# unidades transient). Corre en su propio cgroup, independiente del de este
# script y del de squidmanager.service -imprescindible, ver nota de diseno
# arriba-.
# --setenv=HOME=/root: una unidad transient de systemd-run NO hereda ni
# fija HOME por si sola (a diferencia de un shell de login normal), y
# `git` lo necesita para ubicar la config global -sin esto, "git config
# --global" en upgrade-nativo.sh/install-nativo.sh fallaba con "fatal:
# $HOME not set" ni bien arrancaba. Bug real, quedo tapado mucho tiempo
# por el de mas abajo (el cgroup matando el proceso antes de llegar a
# ejecutar ningun git): recien se vio al arreglar ese otro. Este script
# ya corre como root siempre (ver la nota de diseno arriba), asi que
# /root es el HOME correcto sin ninguna ambiguedad.
systemd-run --unit="$UNIDAD" --collect --property=Type=oneshot \
    --setenv=INSTALL_DIR="$INSTALL_DIR" --setenv=BRANCH="$RAMA" --setenv=HOME=/root \
    --setenv=SQUIDMGR_RESULT_FILE="$RESULTADO" --setenv=TARGET_COMMIT="$COMMIT_OBJETIVO" \
    bash "$INSTALL_DIR/upgrade-nativo.sh" \
    || log "systemd-run fallo al lanzar la actualizacion"
