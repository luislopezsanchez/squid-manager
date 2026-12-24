"""Auditoría 2026-12-24, SEC-1: un secreto guardado no viaja a un destino distinto sin volver a escribirlo."""
from types import SimpleNamespace as N

import pytest
from fastapi import HTTPException

from app.models.monitored_node import MonitoredNode
from app.models.parent_proxy import ParentProxy
from app.models.smtp_config import SmtpConfig
from app.routes import central as C
from app.routes import parent_proxy as P
from app.routes import smtp as S
from app.utils.secretos import falta_reescribir
from tests.bd_sqlite import nueva_sesion

ADMIN = N(id=1, username="admin")


@pytest.mark.parametrize("guardado,nuevo,antes,despues,esperado", [
    (True, False, ("a", 1), ("a", 1), False),     # mismo destino: se reutiliza
    (True, False, ("a", 1), (" a ", "1"), False),  # mismo destino escrito distinto
    (True, False, ("a", 1), ("b", 1), True),       # otro host
    (True, False, ("a", 1), ("a", 2), True),       # otro puerto
    (True, True, ("a", 1), ("b", 1), False),       # otro host, pero con contraseña nueva
    (False, False, ("a", 1), ("b", 1), False),     # no había nada que filtrar
])
def test_regla(guardado, nuevo, antes, despues, esperado):
    assert falta_reescribir(guardado, nuevo, antes, despues) is esperado


def test_smtp_no_guarda_otro_servidor_con_la_clave_anterior(monkeypatch):
    db = nueva_sesion()
    db.add(SmtpConfig(id=1, smtp_host="mail.empresa.com", smtp_port=587, smtp_user="avisos", smtp_password="secreta"))
    db.commit()
    with pytest.raises(HTTPException) as e:
        S.update_config(S.SmtpConfigIn(smtp_host="atacante.example", smtp_port=587, smtp_user="avisos"),
                        db=db, current_admin=ADMIN)
    assert e.value.status_code == 400
    assert db.query(SmtpConfig).one().smtp_host == "mail.empresa.com"
    # El mismo servidor sin reescribir la clave sigue funcionando.
    S.update_config(S.SmtpConfigIn(smtp_host="mail.empresa.com", smtp_port=587, smtp_user="avisos", smtp_from="a@b.c"),
                    db=db, current_admin=ADMIN)
    assert db.query(SmtpConfig).one().smtp_password == "secreta"


def test_la_prueba_del_proxy_padre_no_manda_la_clave_a_otro_host(monkeypatch):
    db = nueva_sesion()
    db.add(ParentProxy(id=1, host="padre.empresa", port=3128, username="u", password="secreta"))
    db.commit()
    enviados = []
    monkeypatch.setattr(P, "probar_padre", lambda **k: enviados.append(k) or (True, "ok"))
    with pytest.raises(HTTPException):
        P.test_config(P.ParentProxyTest(host="atacante.example", port=3128, username="u", password=P.MARCADOR), db=db, _=ADMIN)
    assert enviados == []
    P.test_config(P.ParentProxyTest(host="padre.empresa", port=3128, username="u", password=P.MARCADOR), db=db, _=ADMIN)
    assert enviados[0]["password"] == "secreta"


def test_cambiar_la_url_de_un_nodo_exige_su_contrasena(monkeypatch):
    db = nueva_sesion()
    monkeypatch.setattr(C, "_requerir_habilitado", lambda db: None)
    db.add(MonitoredNode(id=1, name="Norte", url="http://10.0.0.5:8000", tipo="squidmanager", username="api",
                         password="secreta", enabled=True))
    db.commit()
    with pytest.raises(HTTPException) as e:
        C.update_node(1, C.NodeUpdate(url="http://atacante.example:8000"), db=db, current_admin=ADMIN)
    assert e.value.status_code == 400
    assert db.query(MonitoredNode).one().url == "http://10.0.0.5:8000"
    C.update_node(1, C.NodeUpdate(url="http://10.0.0.6:8000", password="otra"), db=db, current_admin=ADMIN)
    assert db.query(MonitoredNode).one().password == "otra"
