"""Auditoría 2026-12-24, DEP-4: el panel se sirve también por HTTPS (autofirmado por defecto), con redirección
opcional, HSTS solo si se pide y publicación en una IP concreta."""
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parents[2]
FRONT = RAIZ / "frontend"


def test_nginx_tiene_servidor_https_y_redireccion_salvo_health():
    t = (FRONT / "nginx-servidores.conf.template").read_text(encoding="utf-8")
    assert "listen 443 ssl;" in t and "ssl_protocols TLSv1.2 TLSv1.3;" in t
    assert '"~:1:/health$"    0;' in t and "return 301 https://$host:${WEB_TLS_PORT}$request_uri;" in t
    assert '"~^127\\.0\\.0\\.1:" 0;' in t  # el healthcheck del contenedor no se redirige
    assert t.count("include /etc/nginx/panel.conf;") == 2
    # HSTS solo por HTTPS y con PANEL_HSTS=1 (con el autofirmado dejaria el panel inaccesible)
    assert '"1:https" "max-age=31536000";' in t


def test_cabeceras_en_todas_las_locations():
    c = (FRONT / "nginx.conf").read_text(encoding="utf-8")
    n = c.count('add_header X-Frame-Options "DENY" always;')
    assert c.count("add_header Strict-Transport-Security $hsts always;") == n
    assert c.count("add_header Permissions-Policy") == n


def test_imagen_genera_certificado_si_no_hay():
    d = (FRONT / "Dockerfile").read_text(encoding="utf-8")
    assert "/docker-entrypoint.d/10-panel-tls.sh" in d and "EXPOSE 80 443" in d
    # Sin bit de ejecucion el entrypoint de nginx lo salta y nginx no arranca (pasaba con COPY --chmod en el CI).
    assert "RUN chmod 755 /docker-entrypoint.d/10-panel-tls.sh" in d
    s = (FRONT / "10-panel-tls.sh").read_text(encoding="utf-8")
    assert '[ -s "$D/panel.crt" ] && [ -s "$D/panel.key" ] && exit 0' in s   # respeta el certificado propio
    assert 'chmod 600 "$D/panel.key"' in s


def test_compose_publica_https_en_la_ip_elegida():
    for nombre in ("docker-compose.yml", "docker-compose.images.yml"):
        c = yaml.safe_load((RAIZ / nombre).read_text(encoding="utf-8"))
        f = c["services"]["frontend"]
        assert "${WEB_BIND:-0.0.0.0}:${WEB_TLS_PORT:-3443}:443" in f["ports"], nombre
        assert "frontend-tls:/etc/nginx/tls" in f["volumes"] and "frontend-tls" in c["volumes"]


def test_nativo_sirve_https_y_no_cambia_instalaciones_existentes():
    s = (RAIZ / "install-nativo.sh").read_text(encoding="utf-8")
    assert "listen ${WEB_TLS_PORT} ssl;" in s
    assert 'if [ -f "$INSTALL_DIR/.env" ]; then WEB_HTTP_REDIRECT=0; else WEB_HTTP_REDIRECT=1; fi' in s
