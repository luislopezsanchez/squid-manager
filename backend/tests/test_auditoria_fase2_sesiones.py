"""Auditoría 2026-12-24, ACC-3 (cierre de sesión en el servidor) y ACC-4 (nombres intentados en la auditoría)."""
import time
from types import SimpleNamespace as N

import pytest
from fastapi import BackgroundTasks, HTTPException

from app.models.admin import Admin
from app.models.audit_log import AuditLog
from app.routes import auth as rutas_auth
from app.services.auth_service import create_access_token, get_current_admin, get_password_hash as hash_password
from tests.bd_sqlite import nueva_sesion

PETICION = N(url=N(path="/api/auth/me"), client=N(host="203.0.113.5"), headers={})


@pytest.fixture
def db():
    s = nueva_sesion()
    s.add(Admin(username="ana", password_hash=hash_password("clave-larga-1"), role="admin", is_active=True,
                must_change_password=False, password_changed_at=None))
    s.commit()
    return s


def test_salir_invalida_el_token_en_el_servidor(db):
    # Sin esperas: un token del mismo segundo que el cierre también cae (lo encontró la prueba en vivo: iat va en
    # segundos enteros y antes sobrevivía), y un login inmediatamente posterior vale.
    token = create_access_token({"sub": "ana"})
    assert get_current_admin(PETICION, token, db).username == "ana"
    time.sleep(0.01)
    rutas_auth.logout(current_admin=db.query(Admin).one(), db=db)
    with pytest.raises(HTTPException) as e:
        get_current_admin(PETICION, token, db)
    assert e.value.status_code == 401
    time.sleep(0.01)
    assert get_current_admin(PETICION, create_access_token({"sub": "ana"}), db).username == "ana"
    assert db.query(AuditLog).filter_by(action="logout").count() == 1


def _login_fallido(db, monkeypatch, usuario):
    monkeypatch.setattr(rutas_auth.modules_service, "is_enabled", lambda *a, **k: False)
    monkeypatch.setattr(rutas_auth, "_get_client_ip", lambda r: "203.0.113.5")
    # _login directo: la SQLite en memoria no se comparte con el hilo de run_in_threadpool.
    with pytest.raises(rutas_auth._LoginFallido):
        rutas_auth._login(PETICION, BackgroundTasks(), N(username=usuario, password="mala-clave-x"), db)
    return db.query(AuditLog).filter_by(action="login_failed").order_by(AuditLog.id.desc()).first().admin_username


def test_la_auditoria_no_guarda_nombres_de_cuentas_inexistentes(db, monkeypatch):
    assert _login_fallido(db, monkeypatch, "ana") == "ana"
    assert _login_fallido(db, monkeypatch, "MiClaveSecreta123") == "(cuenta inexistente)"
