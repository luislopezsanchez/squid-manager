"""Auditoría 2026-12-24 (PRU-1, ACC-1): recorre TODAS las rutas de la API por HTTP y comprueba que exigen sesión,
que el rol de solo lectura no escribe y que lo de máximo impacto es solo del superadmin. Una ruta nueva que olvide
su dependencia de autenticación hace fallar esta prueba."""
import re

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

import tests.bd_sqlite as bd
from app.database import get_db
from app.main import app
from app.models.admin import Admin
from app.services.auth_service import create_access_token

PUBLICAS = {("POST", "/api/auth/login"), ("GET", "/"), ("GET", "/health")}
# Escrituras que el rol de solo lectura puede hacer a propósito.
ESCRITURAS_DE_LECTOR = {
    ("PUT", "/api/admins/change-password"), ("PUT", "/api/self/change-password"),
    ("POST", "/api/ai/preguntar"), ("POST", "/api/contact"),
    ("POST", "/api/auth/logout"),   # cerrar la propia sesion (ACC-3); ademas, llamarla invalidaria el token del barrido
}
SOLO_SUPERADMIN = {
    ("POST", "/api/backup/restore"), ("POST", "/api/backup/restore-v2"), ("POST", "/api/backup/export-v2"),
    ("POST", "/api/backup/analyze-squid-conf"), ("POST", "/api/backup/apply-squid-import"),
    ("PUT", "/api/kerberos/config"), ("POST", "/api/kerberos/keytab"), ("DELETE", "/api/kerberos/keytab"),
    ("PUT", "/api/central/config"), ("POST", "/api/central/nodes"), ("PUT", "/api/central/nodes/{node_id}"),
    ("DELETE", "/api/central/nodes/{node_id}"), ("POST", "/api/central/test"),
    ("PUT", "/api/ai/config"), ("POST", "/api/ai/probar-proveedor"), ("POST", "/api/ai/probar-embeddings"),
    ("DELETE", "/api/logs/historical/{year}/{month}"),
    ("PUT", "/api/admins/{admin_id}"),
}
NO_ES_DEL_SUPERADMIN = "Solo el superadmin"


async def _sin_arranque(scope, receive, send):
    """La app sin su lifespan (que lanza los hilos de fondo): asi el cliente puede quedar abierto y reutilizar
    un solo event loop; sin eso cada peticion arranca y cierra uno, ~1 s cada una."""
    if scope["type"] == "lifespan":
        while (await receive())["type"] != "lifespan.shutdown":
            await send({"type": "lifespan.startup.complete"})
        await send({"type": "lifespan.shutdown.complete"})
        return
    await app(scope, receive, send)


@pytest.fixture(scope="module")
def cliente():
    original = bd.create_engine
    bd.create_engine = lambda url: create_engine(url, poolclass=StaticPool, connect_args={"check_same_thread": False})
    try:
        db = bd.nueva_sesion()
    finally:
        bd.create_engine = original
    for nombre, rol in (("lector", "viewer"), ("admin1", "admin")):
        db.add(Admin(username=nombre, password_hash="x", role=rol, is_active=True,
                     must_change_password=False, password_changed_at=None))
    db.commit()
    app.dependency_overrides[get_db] = lambda: db
    try:
        with TestClient(_sin_arranque, raise_server_exceptions=False) as c:
            yield c
    finally:
        app.dependency_overrides.pop(get_db, None)
        db.close()


def _rutas():
    for r in app.routes:
        if isinstance(r, APIRoute):
            for m in sorted(r.methods - {"HEAD"}):
                yield m, r.path, re.sub(r"\{[^}]+\}", "1", r.path)


def _token(nombre):
    return {"Authorization": "Bearer " + create_access_token({"sub": nombre})}


def test_hay_rutas_que_recorrer():
    assert len(list(_rutas())) > 150


def test_toda_ruta_exige_sesion(cliente):
    abiertas = [(m, p) for m, p, u in _rutas() if (m, p) not in PUBLICAS and cliente.request(m, u).status_code != 401]
    assert abiertas == []


def test_el_lector_no_escribe(cliente):
    h = _token("lector")
    permitidas = [(m, p) for m, p, u in _rutas()
                  if m != "GET" and (m, p) not in PUBLICAS | ESCRITURAS_DE_LECTOR
                  and cliente.request(m, u, headers=h).status_code != 403]
    assert permitidas == []


def test_lo_de_maximo_impacto_es_solo_del_superadmin(cliente):
    h = _token("admin1")
    existentes = {(m, p) for m, p, _ in _rutas()}
    assert SOLO_SUPERADMIN <= existentes, SOLO_SUPERADMIN - existentes
    abiertas = []
    for m, p, u in _rutas():
        if (m, p) in SOLO_SUPERADMIN:
            r = cliente.request(m, u, headers=h)
            if r.status_code != 403 or NO_ES_DEL_SUPERADMIN not in r.text:
                abiertas.append((m, p, r.status_code))
    assert abiertas == []


def test_un_proxy_que_no_resuelve_no_se_busca_en_cada_peticion(monkeypatch):
    import app.middleware as mw
    llamadas = []

    def falla(*a, **k):
        llamadas.append(a)
        raise OSError("no resuelve")
    monkeypatch.setattr(mw.socket, "getaddrinfo", falla)
    monkeypatch.setattr(mw, "_trusted_cache", (0.0, set()))
    for _ in range(5):
        assert mw._trusted_proxy_ips() == set()
    assert len(llamadas) == len(mw._TRUSTED_PROXY_HOSTS)
