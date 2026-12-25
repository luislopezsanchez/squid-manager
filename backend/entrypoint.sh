#!/bin/bash
# El contenedor arranca como root para poder corregir el dueño de
# /etc/squid (el único volumen compartido en el que este backend ESCRIBE:
# squid_passwd, squid_digest, el keytab de Kerberos, el propio squid.conf) y
# después baja privilegios al usuario 'squidmgr' antes de ejecutar la
# aplicación de verdad. Sin este paso, una instalación que ya existía antes
# de que el backend dejara de correr como root se quedaría sin poder
# escribir ahí (Docker solo aplica los permisos de la imagen la PRIMERA vez
# que un volumen nombrado se crea vacío; uno ya poblado conserva el dueño
# viejo, root, para siempre si nadie lo corrige).
#
# squid-spool y squid-logs NO se tocan a propósito: este backend solo LEE de
# ahí (estadísticas de disco, logs), nunca escribe, y ambos ya quedan
# legibles por el grupo 'proxy' (gid 13, el mismo que usa este usuario) sin
# necesidad de chown. Hacer un chown -R sobre squid-spool además sería
# potencialmente muy lento: es el directorio de caché de Squid, que puede
# tener cientos de miles de archivos.
set -euo pipefail

mkdir -p /etc/squid
# Estado de los hilos de fondo (volumen backend-state, ver app/utils/estado.py).
if [ -n "${STATE_DIR:-}" ]; then
    mkdir -p "$STATE_DIR" && chown squidmgr:proxy "$STATE_DIR" && chmod 750 "$STATE_DIR"
fi
# Todo /etc/squid pasa al usuario del backend EXCEPTO ssl_cert: ahi esta la clave privada de la CA de
# SSL-bump, que el backend nunca lee (solo el certificado publico). Antes se le entregaba tambien, y
# comprometer el backend permitia hacer MITM de todos los clientes que confian en esa CA.
find /etc/squid -path /etc/squid/ssl_cert -prune -o -exec chown squidmgr:proxy {} +
if [ -d /etc/squid/ssl_cert ]; then
    chown proxy:proxy /etc/squid/ssl_cert
    chmod 755 /etc/squid/ssl_cert
    [ -f /etc/squid/ssl_cert/squid-ca.key ] && chown proxy:proxy /etc/squid/ssl_cert/squid-ca.key && chmod 600 /etc/squid/ssl_cert/squid-ca.key
    [ -f /etc/squid/ssl_cert/squid-ca.crt ] && chown proxy:proxy /etc/squid/ssl_cert/squid-ca.crt && chmod 644 /etc/squid/ssl_cert/squid-ca.crt
fi

# PROJECT_DIR es un bind-mount del directorio del proyecto en el HOST. El backend solo escribe en el
# .update_state.json (en su sitio, sin temporal + rename): el directorio no es suyo (auditoria 2026-12-24, DEP-2)
# y el .env tampoco (DEP-3): el puerto publicado lo cambia el servicio de actualizacion, que corre como root.
if [ -n "${PROJECT_DIR:-}" ] && [ -d "$PROJECT_DIR" ]; then
    # El repo montado es de otro usuario: git solo lo lee si se autoriza ese directorio, y solo ese (DEP-8).
    gosu squidmgr git config --global safe.directory "$PROJECT_DIR"
    [ -e "$PROJECT_DIR/.update_state.json" ] || install -m 644 /dev/null "$PROJECT_DIR/.update_state.json"
    [ -L "$PROJECT_DIR/.update_state.json" ] || chown squidmgr:proxy "$PROJECT_DIR/.update_state.json"
fi

exec gosu squidmgr "$@"
