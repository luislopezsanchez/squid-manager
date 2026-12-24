"""Auditoría 2026-12-24, INJ-1 / INJ-2: una copia manipulada (v1 o v2) no puede colar directivas en squid.conf,
y el generador rechaza cualquier valor que partiría una línea aunque llegue a la base por otra vía."""
import pytest
from fastapi import HTTPException

from app.models.access_rule import AccessRule
from app.models.user_group import UserGroup, UserGroupMember
from app.services import backup_v2_service as b2
from app.services.config_generator import ConfigInseguraError, generate_squid_config
from app.services.squid_names import es_usuario_acl
from app.routes import backup as bk
from tests.test_backup_con_base import _backup, _db_vacia, _restaurar, _sembrar


@pytest.fixture
def db(monkeypatch):
    sesion = _db_vacia()
    monkeypatch.setattr(bk, "mark_dirty", lambda: None)
    yield sesion
    sesion.close()

INYECCION = "a\nhttp_access allow all"


@pytest.mark.parametrize("valor,ok", [
    ("ana", True), ("juan@empresa.com", True), ("DOM\\pepe", True), ("josé", True),
    (INYECCION, False), ("a b", False), ('"/etc/squid/ldap_helper.conf"', False),
    ("-i", False), ("#x", False), ("", False), (None, False),
])
def test_regla_de_usuario_acl(valor, ok):
    assert es_usuario_acl(valor) is ok


@pytest.mark.parametrize("cambio", [
    lambda b: b["user_groups"][0]["members"].append(INYECCION),
    lambda b: b["user_groups"][0]["members"].append('"/etc/shadow"'),
    lambda b: b["acls"][0].update(value='"/etc/squid/ldap_helper.conf"'),
    lambda b: b["access_rules"][0].update(action="allow all\nhttp_access allow"),
    lambda b: b["proxy_users"].append({"username": "-i", "enabled": True}),
    lambda b: b["ldap_users"].append({"username": INYECCION, "enabled": True}),
    lambda b: b.update(navigation_quotas=[{"username": INYECCION, "quota_bytes": 1}]),
    lambda b: b.update(delay_pools=[{"pool_class": 1, "parameters": "64000/64000", "acl_name": "all http_access", "enabled": True}]),
])
def test_v1_manipulada_se_rechaza(db, cambio):
    backup = _backup()
    cambio(backup)
    with pytest.raises(HTTPException) as e:
        _restaurar(db, backup)
    assert e.value.status_code == 400


def _paquete_v2(db):
    _sembrar(db)
    return b2.leer_paquete(b2.exportar(db, "admin", "1.0.14", incluir_listas=False))


@pytest.mark.parametrize("cambio", [
    lambda c: c["user_groups"][0]["members"].append(INYECCION),
    lambda c: c["access_rules"].append({"action": "allow all\nhttp_access allow", "acl_names": "redes"}),
    lambda c: c["acls"].append({"name": "x", "type": "src", "value": '"/etc/passwd"', "source": "inline"}),
    lambda c: c["acls"].append({"name": "y", "type": "dstdomain", "source": "file", "sync_url": "http://interno/lista"}),
    lambda c: c.setdefault("ldap_users", []).append({"username": INYECCION}),
    lambda c: c.setdefault("monitored_nodes", []).append({"name": "n", "url": "file:///etc/passwd", "username": "a"}),
])
def test_v2_manipulada_se_rechaza(db, cambio):
    paquete = _paquete_v2(db)
    cambio(paquete.config)
    with pytest.raises((HTTPException, b2.BackupError)):
        b2.restaurar(_db_vacia(), paquete, modo="combinar", simular=False)


def test_v2_no_restaura_modulos_salvo_superadmin(db):
    paquete = _paquete_v2(db)
    paquete.config["modulos"] = {"analisis": False}
    informe = b2.restaurar(_db_vacia(), paquete, modo="combinar", simular=True)
    assert any("superadmin" in a for a in informe.avisos)


def test_generador_descarta_miembro_inseguro_y_aborta_ante_salto_de_linea(db):
    g = UserGroup(name="ventas")
    db.add(g)
    db.flush()
    db.add_all([UserGroupMember(group_id=g.id, username="ana"), UserGroupMember(group_id=g.id, username='"/etc/shadow"')])
    db.add(AccessRule(action="allow", acl_names="ventas", order=1, enabled=True))
    db.commit()
    conf = generate_squid_config(db)
    assert "proxy_auth ana" in conf and "/etc/shadow" not in conf

    db.add(UserGroupMember(group_id=g.id, username="b"))
    db.query(UserGroup).filter_by(id=g.id).update({"description": "x"})
    db.query(AccessRule).update({"acl_names": "ventas\nhttp_access allow all"})
    db.commit()
    with pytest.raises(ConfigInseguraError):
        generate_squid_config(db)
