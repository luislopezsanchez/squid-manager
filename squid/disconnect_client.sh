#!/bin/sh
# Termina las conexiones abiertas de UN cliente (boton "desconectar" del panel, modo nativo). Lo ejecuta el backend
# via sudo -n (ver install-nativo.sh, seccion de sudoers). Auditoria 2026-12-24, DEP-5: antes sudoers permitia
# "conntrack -D -s *", y el comodin de sudo admite cualquier resto de argumentos (otra red, -F, ...). Aqui solo
# pasa una IP de host valida.
set -eu
[ "$#" -eq 1 ] || { echo "uso: $0 IP" >&2; exit 2; }
IP="$(python3 -I -c 'import ipaddress, sys; print(ipaddress.ip_address(sys.argv[1]))' "$1" 2>/dev/null)" \
    || { echo "IP no valida: $1" >&2; exit 2; }
for c in /usr/sbin/conntrack /usr/bin/conntrack; do
    [ -x "$c" ] && exec "$c" -D -s "$IP"
done
echo "No se encontro el comando 'conntrack'" >&2
exit 3
