"""Auditoría 2026-12-24: REN-4 (ACLs sin uso en una pasada), FUN-3 (código muerto) y FUN-4 (una sola forma del usuario)."""
import importlib.util
from pathlib import Path

from app.models.access_rule import AccessRule
from app.models.acl import Acl
from app.routes.acls import list_unused_acls
from app.services import quota_service
from tests.bd_sqlite import nueva_sesion

RUTA_HELPER = Path(__file__).resolve().parents[2] / "squid" / "auth_helper.py"


def _helper():
    spec = importlib.util.spec_from_file_location("auth_helper_fun4", RUTA_HELPER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_acls_sin_uso():
    db = nueva_sesion()
    for n in ("usada", "libre", "negada"):
        db.add(Acl(name=n, type="dstdomain", value=".x.com"))
    db.add(AccessRule(action="allow", acl_names="usada !negada"))
    db.commit()
    assert list_unused_acls(db=db, _=None) == ["libre"]


def test_funcion_muerta_borrada():
    assert not hasattr(quota_service, "siguiente_inicio_periodo")


def test_helper_solo_acepta_el_usuario_decodificado(monkeypatch):
    h = _helper()
    vistos = []
    monkeypatch.setattr(h, "authenticate", lambda u, p: vistos.append((u, p)) or u == "a.b")
    assert h.handle("a%2Eb clave%20x") == "OK"
    assert vistos == [("a.b", "clave x")]
    vistos.clear()
    monkeypatch.setattr(h, "authenticate", lambda u, p: vistos.append((u, p)) or u == "a%2Eb")
    assert h.handle("a%2Eb x") == "ERR"          # antes entraba probando la forma literal
    assert vistos == [("a.b", "x")]
