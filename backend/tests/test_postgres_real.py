"""Pruebas contra un PostgreSQL de verdad (auditoría 2026-12-24, PRU-1): las migraciones, los UPSERT de los resúmenes
y las consultas que SQLite no reproduce igual. Solo corren con PG_TEST_URL (el job «PostgreSQL» del CI levanta uno y
aplica las migraciones antes); sin ella se saltan."""
import gzip
import os

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

URL = os.environ.get("PG_TEST_URL")
pytestmark = pytest.mark.skipif(not URL, reason="sin PG_TEST_URL: no hay un PostgreSQL de pruebas")

T = 1_790_000_000


@pytest.fixture
def sesiones():
    motor = create_engine(URL)
    with motor.begin() as c:
        c.execute(text("TRUNCATE ru_total, ru_lat, ru_status, ru_user, ru_domain, ru_ipuser, ru_state, "
                       "navigation_quotas, group_quotas, user_group_members, user_groups CASCADE"))
    yield sessionmaker(bind=motor)
    motor.dispose()


def test_migraciones_al_dia(sesiones):
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    cabeza = ScriptDirectory.from_config(Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))).get_current_head()
    with sesiones() as db:
        assert db.execute(text("SELECT version_num FROM alembic_version")).scalar() == cabeza


def test_resumenes_reanudan_sin_duplicar_en_postgres(sesiones, tmp_path, monkeypatch):
    from app.services import rollup_service as ru
    linea = lambda i, u="ana": f"{T + i}.000 5 10.0.0.1 TCP_MISS/200 100 GET http://ejemplo.com/{i} {u} HIER_DIRECT/1.2.3.4 text/html\n"  # noqa: E731
    (tmp_path / "archive").mkdir()
    with gzip.open(tmp_path / "archive" / "access.log-20261201.gz", "wt") as f:
        f.writelines(linea(i) for i in range(10))
    (tmp_path / "access.log").write_text("".join(linea(100 + i, "Ana") for i in range(3)))
    monkeypatch.setattr(ru, "SessionLocal", sesiones)
    monkeypatch.setattr(ru, "ACCESS_LOG_PATH", str(tmp_path / "access.log"))
    monkeypatch.setattr(ru, "_BATCH_LINES", 3)
    monkeypatch.setattr(ru, "_ready", False)
    monkeypatch.setattr(ru, "_fallo", {"ultimo": None})

    volcar, n = ru._volcar, {"i": 0}

    def falla_al_tercero(db, ag):
        n["i"] += 1
        if n["i"] == 3:
            raise RuntimeError("corte")
        volcar(db, ag)

    monkeypatch.setattr(ru, "_volcar", falla_al_tercero)
    with pytest.raises(RuntimeError):
        ru.tick()
    monkeypatch.setattr(ru, "_volcar", volcar)
    ru.tick()
    ru.tick()
    with sesiones() as db:
        assert db.execute(text("SELECT SUM(requests) FROM ru_total")).scalar() == 13
        usuarios = dict(db.execute(text("SELECT username, SUM(requests) FROM ru_user GROUP BY username")).all())
    assert usuarios == {"ana": 10, "Ana": 3}


def test_cuota_sin_distinguir_mayusculas_en_postgres(sesiones, monkeypatch):
    from app.models.group_quota import GroupQuota
    from app.models.navigation_quota import NavigationQuota
    from app.models.user_group import UserGroup, UserGroupMember
    from app.services import quota_service as qs

    with sesiones() as db:
        db.add(NavigationQuota(username="ana", quota_bytes=10**9, quota_period="daily", quota_bytes_used=0))
        g = UserGroup(name="ventas")
        db.add(g)
        db.flush()
        db.add(UserGroupMember(group_id=g.id, username="Luis"))
        db.add(GroupQuota(group_name="ventas", quota_bytes=10**9, quota_period="daily", quota_bytes_used=0))
        db.commit()
        monkeypatch.setattr(qs, "parse_line", lambda l: {"user": l.split()[0], "bytes": int(l.split()[1])})
        qs._acumular_consumo(db, ["Ana 100", "ANA 50", "luis 7"])
        assert db.query(NavigationQuota).one().quota_bytes_used == 150
        assert db.query(GroupQuota).one().quota_bytes_used == 7
