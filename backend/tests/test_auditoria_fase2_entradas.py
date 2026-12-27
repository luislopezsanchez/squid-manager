"""Auditoría 2026-12-24, entradas: INJ-4 (rutas de Squid), INJ-6 (marcado en el PDF), INJ-7 (comodines de LIKE)."""
import pytest
from fastapi import HTTPException

from app.models.acl import Acl
from app.services.squid_names import validate_setting_value
from tests.bd_sqlite import nueva_sesion


@pytest.mark.parametrize("clave,valor", [
    ("access_log", "/var/log/squid/access.log"), ("access_log", "/var/log/squid/a.log squid"),
    ("cache_log", "/var/log/squid/cache.log"), ("cache_store_log", "none"),
    ("cache_dir", "ufs /var/spool/squid 100 16 256"), ("cache_dir", "aufs /var/spool/squid/c2 500 16 256"),
    ("visible_hostname", "/etc/passwd"),     # no es una ruta de Squid: solo la regla general
])
def test_rutas_validas(clave, valor):
    assert validate_setting_value(clave, valor) == valor


@pytest.mark.parametrize("clave,valor", [
    ("access_log", "/etc/cron.d/x"), ("access_log", "/var/log/squid/../../../etc/x"), ("cache_log", "relativa.log"),
    ("cache_store_log", "/tmp/x"), ("cache_dir", "ufs /etc 100 16 256"), ("cache_dir", "ufs /var/spool/squidx 1 1 1"),
])
def test_rutas_fuera_de_squid(clave, valor):
    with pytest.raises(HTTPException) as e:
        validate_setting_value(clave, valor)
    assert e.value.status_code == 400


def test_la_restauracion_v2_aplica_la_misma_regla():
    from app.services.backup_v2_service import BackupError, _validar_setting
    with pytest.raises(BackupError):
        _validar_setting("access_log", "/etc/cron.d/x")


def test_el_pdf_escapa_usuarios_y_dominios():
    from app.services.pdf_report_service import _esc
    assert _esc('<img src="x"/>') == '&lt;img src="x"/&gt;'
    assert _esc("a&b") == "a&amp;b"


def test_busqueda_sin_comodines():
    from app.routes.search import buscar_referencias
    db = nueva_sesion()
    db.add_all([Acl(name="a1", type="dstdomain", value="ejemplo.com"), Acl(name="b_2", type="dstdomain", value="x.com")])
    db.commit()
    nombres = lambda q: [a["name"] for a in buscar_referencias(q=q, db=db, _=None)["acls"]]  # noqa: E731
    assert nombres("%") == [] and nombres("_") == ["b_2"]


def test_backup_y_xlsx_con_limite_descomprimido(monkeypatch):
    import io
    import zipfile

    from app.services import backup_v2_service as b2
    from app.services import user_import_service as ui

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", '{"formato": "%s", "version_formato": 1, "sha256": {"config.json": "x", "a.bin": "y"}}' % b2.FORMATO)
        z.writestr("config.json", "{}")
        z.writestr("a.bin", b"\0" * 4096)
    monkeypatch.setattr(b2, "MAX_TOTAL_BYTES", 1024)
    with pytest.raises(b2.BackupError, match="demasiado grande"):
        b2.leer_paquete(buf.getvalue())

    monkeypatch.setattr(ui, "MAX_XLSX_DESCOMPRIMIDO", 1024)
    with pytest.raises(ValueError, match="demasiado grande"):
        ui._leer_xlsx(buf.getvalue())
    with pytest.raises(ValueError, match="XLSX"):
        ui._leer_xlsx(b"no es un zip")


def test_nginx_comprueba_la_sesion_antes_de_la_subida_grande():
    from pathlib import Path
    raiz = Path(__file__).resolve().parents[2]
    for p in (raiz / "frontend/nginx.conf", raiz / "install-nativo.sh"):
        s = p.read_text(encoding="utf-8")
        i = s.index("location ~ ^/api/(acls/bulk-domains|backup/")
        assert "auth_request /_sesion;" in s[i:i + 200] and "location = /_sesion" in s


@pytest.mark.parametrize("valor,denegado", [
    ("http://169.254.169.254/latest/meta-data", True), ("ldap://169.254.1.2:389", True), ("[fe80::1]", True),
    ("0.0.0.0", True), ("http://192.168.1.10:11434", False), ("smtp.ejemplo.invalid", False), ("10.0.0.5:514", False),
])
def test_destinos_salientes(valor, denegado):
    from app.utils import destinos
    assert destinos.denegado(destinos.host_de(valor)) is denegado


def test_destinos_configurables(monkeypatch):
    from app.config import settings
    from app.utils import destinos
    monkeypatch.setattr(settings, "SALIENTES_DENEGADAS", "10.0.0.0/8")
    with pytest.raises(HTTPException):
        destinos.comprobar("https://10.1.2.3/v1", "proveedor de IA")


def test_las_listas_de_categorias_no_siguen_redirecciones_a_redes_denegadas(monkeypatch):
    import httpx
    from app.services import category_sync_service as cs

    class _Resp:
        def __init__(self, url, status, location=None, cuerpo=b""):
            self.url, self.status_code, self.headers, self._cuerpo = httpx.URL(url), status, {"location": location} if location else {}, cuerpo
            self.is_redirect = status in (301, 302)

        def raise_for_status(self):
            pass

        def iter_bytes(self):
            yield self._cuerpo

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    import contextlib
    import socket

    pedidas = []

    @contextlib.contextmanager
    def falso_abrir(destino, ip):
        pedidas.append(str(destino))
        yield _Resp(str(destino), 302, location="https://169.254.169.254/latest")

    monkeypatch.setattr(cs, "_abrir", falso_abrir)
    monkeypatch.setattr(socket, "getaddrinfo", lambda h, p: [(2, 1, 6, "", ("93.184.216.34", p))])
    with pytest.raises(ValueError, match="red no permitida"):
        cs._fetch_domain_list("https://listas.ejemplo/lista.txt")
    assert pedidas == ["https://listas.ejemplo/lista.txt"]
