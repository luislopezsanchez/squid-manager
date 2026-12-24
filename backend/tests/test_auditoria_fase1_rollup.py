"""Auditoría 2026-12-24: DAT-2 (ingesta reanudable sin duplicar), DAT-3 (username acotado, disponible() falso tras un
fallo) y REN-1 (lecturas acotadas del log), sobre rollup_service.tick() con una base SQLite real."""
import gzip
import os

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.services import rollup_service as ru

T = 1_790_000_000


def _linea(i, user="ana"):
    return f"{T + i}.000 5 10.0.0.1 TCP_MISS/200 100 GET http://ejemplo.com/{i} {user} HIER_DIRECT/1.2.3.4 text/html\n"


_TABLAS = """
CREATE TABLE ru_total (h BIGINT PRIMARY KEY, requests BIGINT DEFAULT 0, bytes BIGINT DEFAULT 0, denied BIGINT DEFAULT 0,
  errors BIGINT DEFAULT 0, hits BIGINT DEFAULT 0, misses BIGINT DEFAULT 0, bytes_hit BIGINT DEFAULT 0,
  lat_sum BIGINT DEFAULT 0, lat_n BIGINT DEFAULT 0);
CREATE TABLE ru_lat (h BIGINT, b SMALLINT, n BIGINT DEFAULT 0, PRIMARY KEY (h, b));
CREATE TABLE ru_status (h BIGINT, status SMALLINT, n BIGINT DEFAULT 0, PRIMARY KEY (h, status));
CREATE TABLE ru_user (h BIGINT, username VARCHAR(255), requests BIGINT DEFAULT 0, bytes BIGINT DEFAULT 0,
  denied BIGINT DEFAULT 0, PRIMARY KEY (h, username));
CREATE TABLE ru_domain (h BIGINT, domain VARCHAR(255), requests BIGINT DEFAULT 0, bytes BIGINT DEFAULT 0,
  denied BIGINT DEFAULT 0, denied_bytes BIGINT DEFAULT 0, errors BIGINT DEFAULT 0, lat_sum BIGINT DEFAULT 0,
  lat_n BIGINT DEFAULT 0, PRIMARY KEY (h, domain));
CREATE TABLE ru_ipuser (h BIGINT, ip VARCHAR(64), username VARCHAR(255), requests BIGINT DEFAULT 0,
  PRIMARY KEY (h, ip, username));
CREATE TABLE ru_state (k VARCHAR(255) PRIMARY KEY, v TEXT NOT NULL);
"""


@pytest.fixture
def entorno(tmp_path, monkeypatch):
    motor = create_engine(f"sqlite:///{tmp_path / 'ru.db'}")
    with motor.begin() as c:
        for sql in _TABLAS.split(";"):
            if sql.strip():
                c.execute(text(sql))
    monkeypatch.setattr(ru, "SessionLocal", sessionmaker(bind=motor))
    monkeypatch.setattr(ru, "ACCESS_LOG_PATH", str(tmp_path / "access.log"))
    monkeypatch.setattr(ru, "_ready", False)
    monkeypatch.setattr(ru, "_fallo", {"ultimo": None})
    (tmp_path / "archive").mkdir()

    def total():
        with motor.connect() as c:
            return c.execute(text("SELECT COALESCE(SUM(requests), 0) FROM ru_total")).scalar()
    return tmp_path, motor, total


def test_rotado_interrumpido_a_mitad_no_se_cuenta_dos_veces(entorno, monkeypatch):
    d, _, total = entorno
    with gzip.open(d / "archive" / "access.log-20261201.gz", "wt") as f:
        f.writelines(_linea(i) for i in range(10))
    (d / "access.log").write_text("".join(_linea(100 + i) for i in range(3)))
    monkeypatch.setattr(ru, "_BATCH_LINES", 3)

    volcar = ru._volcar
    llamadas = {"n": 0}

    def volcar_que_falla(db, ag):
        llamadas["n"] += 1
        if llamadas["n"] == 3:
            raise RuntimeError("corte a mitad del archivo")
        volcar(db, ag)

    monkeypatch.setattr(ru, "_volcar", volcar_que_falla)
    with pytest.raises(RuntimeError):
        ru.tick()
    assert total() == 6                                    # dos lotes confirmados
    assert ru.disponible(86400) is False                   # DAT-3: tras un fallo, no se usan los agregados

    monkeypatch.setattr(ru, "_volcar", volcar)
    ru.tick()
    assert total() == 13                                   # 10 del rotado + 3 del activo, sin duplicar
    assert ru.disponible(86400) is True
    ru.tick()
    assert total() == 13


def test_lectura_acotada_del_activo_y_de_un_rotado_recien_movido(entorno, monkeypatch):
    d, _, total = entorno
    monkeypatch.setattr(ru, "_MAX_BYTES", 300)             # menos que tres líneas por lectura
    activo = d / "access.log"
    activo.write_text("".join(_linea(i) for i in range(20)))
    ru.tick()
    assert total() == 20
    with open(activo, "a") as f:
        f.writelines(_linea(20 + i) for i in range(5))
    os.rename(activo, d / "archive" / "access.log-20261224")  # rotación: el viejo sigue por su inode
    activo.write_text(_linea(50))
    ru.tick()
    assert total() == 26


def test_linea_gigante_sin_salto_no_atasca(entorno, monkeypatch):
    d, _, total = entorno
    monkeypatch.setattr(ru, "_MAX_BYTES", 300)
    (d / "access.log").write_text("x" * 1000 + "\n" + _linea(1))
    ru.tick()
    assert total() == 1


def test_username_largo_se_acota_a_255():
    from app.services.metrics_service import _parse_log_line
    ag = ru.agregar_lineas([_linea(1, user="u" * 300).rstrip("\n")], _parse_log_line)
    assert [len(u) for _, u in ag.user] == [255]


def test_rotado_comprimido_se_lee_acotado_y_respeta_hasta(tmp_path, monkeypatch):
    from app.services import metrics_service as ms
    ruta = tmp_path / "access.log-20261201.gz"
    with gzip.open(ruta, "wt") as f:
        f.writelines(_linea(i) for i in range(1000))
    monkeypatch.setattr(ms, "_rotated_log_files", lambda: [str(ruta)])
    lineas = list(ms._iter_rotated_lines_reverse(5, hasta=T + 500))
    assert [ms._ts_linea(x) for x in lineas] == [T + 500, T + 499, T + 498, T + 497, T + 496]


def test_read_new_lines_acotado(tmp_path, monkeypatch):
    from app.services import log_service
    activo = tmp_path / "access.log"
    activo.write_text("".join(_linea(i) for i in range(20)))
    monkeypatch.setattr(log_service, "ACCESS_LOG_PATH", str(activo))
    monkeypatch.setattr(ru, "_MAX_BYTES", 300)
    vistas, offset = [], 0
    while True:
        lineas, offset = log_service.read_new_lines(offset)
        if not lineas:
            break
        assert len(lineas) <= 3
        vistas += lineas
    assert len(vistas) == 20 and offset == activo.stat().st_size
