#!/bin/sh
# Certificado del panel (auditoria 2026-12-24, DEP-4): si el volumen /etc/nginx/tls no trae uno propio
# (panel.crt + panel.key), se genera uno autofirmado la primera vez y se conserva en el volumen.
set -e
D=/etc/nginx/tls
[ -s "$D/panel.crt" ] && [ -s "$D/panel.key" ] && exit 0
mkdir -p "$D"
NOMBRE="${PANEL_TLS_NOMBRE:-squidmanager}"
openssl req -x509 -newkey rsa:2048 -nodes -days 825 -subj "/CN=$NOMBRE" \
    -addext "subjectAltName=DNS:$NOMBRE,DNS:localhost,IP:127.0.0.1" \
    -keyout "$D/panel.key" -out "$D/panel.crt" 2>/dev/null
chmod 600 "$D/panel.key"
echo "10-panel-tls.sh: certificado autofirmado creado para $NOMBRE (reemplazalo por uno propio en $D)"
