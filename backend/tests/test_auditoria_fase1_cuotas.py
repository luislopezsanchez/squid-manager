"""Auditoría 2026-12-24, DAT-5: «Ana» en el access.log cuenta para la cuota de «ana» (y para su grupo)."""
from app.models.group_quota import GroupQuota
from app.models.navigation_quota import NavigationQuota
from app.models.user_group import UserGroup, UserGroupMember
from app.services import quota_service as qs
from tests.bd_sqlite import nueva_sesion


def test_consumo_sin_distinguir_mayusculas(monkeypatch):
    db = nueva_sesion()
    db.add(NavigationQuota(username="ana", quota_bytes=10**9, quota_period="daily", quota_bytes_used=0))
    g = UserGroup(name="ventas")
    db.add(g)
    db.flush()
    db.add(UserGroupMember(group_id=g.id, username="Luis"))
    db.add(GroupQuota(group_name="ventas", quota_bytes=10**9, quota_period="daily", quota_bytes_used=0))
    db.commit()
    monkeypatch.setattr(qs, "parse_line", lambda l: {"user": l.split()[0], "bytes": int(l.split()[1])})

    qs._acumular_consumo(db, ["Ana 100", "ANA 50", "ana 1", "luis 7", "LUIS 3"])

    assert db.query(NavigationQuota).one().quota_bytes_used == 151
    assert db.query(GroupQuota).one().quota_bytes_used == 10
