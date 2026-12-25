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
