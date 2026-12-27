"""Revisión externa 2026-12-25, hallazgos medios: SSRF en las listas de categorías, LDAPS sin verificar el
certificado y SMTP sin verificar el certificado ni proteger la contraseña al bajar el cifrado."""
import ast
import contextlib
import socket
import ssl
from pathlib import Path
from types import SimpleNamespace as N

import pytest
from fastapi import HTTPException

from app.models.ldap_config import LdapConfig
from app.models.smtp_config import SmtpConfig
from tests.bd_sqlite import nueva_sesion

RAIZ = Path(__file__).resolve().parents[2]
ADMIN = N(id=1, username="admin")


# --- SSRF: las listas de categorías solo se bajan por https de direcciones públicas ---------------------------
@pytest.mark.parametrize("host", ["127.0.0.1", "10.1.2.3", "192.168.0.10", "172.16.5.5", "::1", "169.254.169.254", "0.0.0.0"])
def test_resolver_rechaza_direcciones_internas(host):
    from app.utils import destinos
    with pytest.raises(ValueError, match="red no permitida"):
        destinos.resolver_publica(host)


def test_resolver_rechaza_un_nombre_si_alguna_direccion_es_interna(monkeypatch):
    from app.utils import destinos
    monkeypatch.setattr(socket, "getaddrinfo", lambda h, p: [(2, 1, 6, "", ("93.184.216.34", p)), (2, 1, 6, "", ("10.0.0.5", p))])
    with pytest.raises(ValueError):
        destinos.resolver_publica("lista.ejemplo")


def test_resolver_permite_la_lan_solo_si_se_pide():
    from app.utils import destinos
    assert destinos.resolver_publica("192.168.0.10", permitir_privadas=True) == "192.168.0.10"
    with pytest.raises(ValueError):  # los metadatos de la nube siguen denegados
        destinos.resolver_publica("169.254.169.254", permitir_privadas=True)


def test_la_descarga_va_a_la_ip_comprobada_y_no_baja_a_http(monkeypatch):
    from app.services import category_sync_service as cs

    vistas = []

    class _Resp:
        is_redirect, status_code = True, 302
        headers = {"location": "http://interno.ejemplo/lista"}

    @contextlib.contextmanager
    def falso_abrir(destino, ip):
        vistas.append((str(destino), ip))
        yield _Resp()

    monkeypatch.setattr(cs, "_abrir", falso_abrir)
    monkeypatch.setattr(socket, "getaddrinfo", lambda h, p: [(2, 1, 6, "", ("93.184.216.34", p))])
    with pytest.raises(ValueError, match="https"):
        cs._fetch_domain_list("https://lista.ejemplo/a.txt")
    assert vistas == [("https://lista.ejemplo/a.txt", "93.184.216.34")]


# --- LDAPS: se verifica el certificado ------------------------------------------------------------------------
def test_el_panel_verifica_el_certificado_ldap_por_defecto():
    from app.routes import ldap as L
    s = L._servidor("ldaps://dc.empresa:636", True, None, 5)
    assert s.tls.validate == ssl.CERT_REQUIRED
    assert L._servidor("ldaps://dc.empresa:636", False, None, 5).tls.validate == ssl.CERT_NONE


def test_la_ca_tiene_que_ser_pem():
    from app.routes import ldap as L
    assert L._validar_ca("  ") is None
    with pytest.raises(HTTPException):
        L._validar_ca("no es un certificado")


def _funcion(ruta, nombre):
    arbol = ast.parse((RAIZ / ruta).read_text(encoding="utf-8"))
    nodo = next(n for n in arbol.body if isinstance(n, ast.FunctionDef) and n.name == nombre)
    nodo.body = [b for b in nodo.body if not (isinstance(b, ast.Expr) and isinstance(b.value, ast.Constant))]  # sin docstring
    return ast.dump(nodo)


def test_los_dos_helpers_de_squid_verifican_igual():
    assert _funcion("squid/auth_helper.py", "_tls_ldap") == _funcion("squid/ldap_group_helper.py", "_tls_ldap")
    for ruta in ("squid/auth_helper.py", "squid/ldap_group_helper.py"):
        assert "tls=_tls_ldap(config)" in (RAIZ / ruta).read_text(encoding="utf-8")


def test_el_helper_verifica_salvo_que_se_desactive(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("auth_helper_prueba", RAIZ / "squid" / "auth_helper.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    ca = tmp_path / "ca.pem"
    ca.write_text("x")
    assert mod._tls_ldap({}).validate == ssl.CERT_REQUIRED
    assert mod._tls_ldap({"verify_cert": "0"}).validate == ssl.CERT_NONE
    assert mod._tls_ldap({"ca_file": str(ca)}).ca_certs_file == str(ca)


def test_el_fichero_de_los_helpers_lleva_la_verificacion_y_la_ca(tmp_path, monkeypatch):
    from app.services import squid_service as ss
    monkeypatch.setattr(ss, "LDAP_CONF_PATH", tmp_path / "ldap_helper.conf")
    monkeypatch.setattr(ss, "LDAP_ALLOWLIST_PATH", tmp_path / "allow")
    monkeypatch.setattr(ss, "LDAP_CA_PATH", tmp_path / "ldap_ca.pem")
    cfg = N(enabled=True, server_url="ldaps://dc", bind_dn="cn=s", bind_password="p", search_base="dc=x",
            user_filter="(uid=%s)", verify_cert=True, ca_cert="-----BEGIN CERTIFICATE-----\nAAA\n")
    assert ss.write_ldap_aux_files(cfg, [])
    conf = (tmp_path / "ldap_helper.conf").read_text()
    assert "verify_cert=1" in conf and f"ca_file={tmp_path / 'ldap_ca.pem'}" in conf
    assert (tmp_path / "ldap_ca.pem").read_text().startswith("-----BEGIN CERTIFICATE-----")


def test_probar_ldap_sin_verificar_no_reutiliza_la_contrasena_guardada():
    from app.routes import ldap as L
    db = nueva_sesion()
    db.add(LdapConfig(id=1, server_url="ldaps://dc", bind_dn="cn=svc", bind_password="secreta", search_base="dc=x",
                      user_filter="(uid=%s)", enabled=True, verify_cert=True))
    db.commit()
    with pytest.raises(HTTPException) as e:
        L.test_ldap_connection(L.LdapTestRequest(server_url="ldaps://dc", bind_dn="cn=svc", bind_password="***",
                                                 search_base="dc=x", verify_cert=False, username="a", password="b"),
                               db=db, _=ADMIN)
    assert e.value.status_code == 400


# --- SMTP: se verifica el certificado y bajar el cifrado exige la contraseña -----------------------------------
class _SmtpFalso:
    vistos: list = []

    def __init__(self, host, port, timeout=None, context=None):
        _SmtpFalso.vistos.append(("conectar", context))

    def ehlo(self):
        pass

    def starttls(self, context=None):
        _SmtpFalso.vistos.append(("starttls", context))

    def login(self, *a):
        pass

    def sendmail(self, *a):
        pass

    def quit(self):
        pass


@pytest.mark.parametrize("cifrado,clase", [("ssl", "SMTP_SSL"), ("starttls", "SMTP")])
def test_smtp_verifica_el_certificado(monkeypatch, cifrado, clase):
    import smtplib
    from app.services import notification_service as ns
    _SmtpFalso.vistos = []
    monkeypatch.setattr(smtplib, clase, _SmtpFalso)
    cfg = N(smtp_host="mail.empresa", smtp_port=587, smtp_user="", smtp_password="", smtp_from="a@empresa",
            smtp_encryption=cifrado)
    ok, _ = ns._enviar_smtp(cfg, ["b@empresa"], "asunto", "cuerpo")
    assert ok
    contextos = [c for _, c in _SmtpFalso.vistos if c is not None]
    assert contextos and all(c.verify_mode == ssl.CERT_REQUIRED and c.check_hostname for c in contextos)


def test_probar_smtp_sin_cifrado_no_reutiliza_la_contrasena(monkeypatch):
    from app.routes import smtp as S
    db = nueva_sesion()
    db.add(SmtpConfig(id=1, smtp_host="mail.empresa", smtp_port=587, smtp_user="avisos", smtp_password="secreta",
                      smtp_encryption="starttls"))
    db.commit()
    with pytest.raises(HTTPException) as e:
        S.test_smtp_endpoint(S.TestSmtpIn(smtp_host="mail.empresa", smtp_port=587, smtp_user="avisos",
                                          smtp_encryption="none", destinatario_prueba="x@empresa"), db=db, _=ADMIN)
    assert e.value.status_code == 400


def test_guardar_smtp_sin_cifrado_exige_la_contrasena():
    from app.routes import smtp as S
    db = nueva_sesion()
    db.add(SmtpConfig(id=1, smtp_host="mail.empresa", smtp_port=587, smtp_user="avisos", smtp_password="secreta",
                      smtp_encryption="ssl"))
    db.commit()
    with pytest.raises(HTTPException):
        S.update_config(S.SmtpConfigIn(smtp_host="mail.empresa", smtp_port=587, smtp_user="avisos", smtp_encryption="none"),
                        db=db, current_admin=ADMIN)
    assert db.query(SmtpConfig).one().smtp_encryption == "ssl"
