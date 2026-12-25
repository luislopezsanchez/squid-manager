"""Auditoría 2026-12-24: DAT-7 (rotación del access.log por inode) y DAT-8 (una sola zona horaria)."""
from zoneinfo import ZoneInfo

from app.services import log_service, rollup_service, timezone_service


def _linea(i):
    return f"{1798000000 + i}.000 5 10.0.0.1 TCP_MISS/200 100 GET http://x{i}.com/ - HIER_DIRECT/1.1.1.1 text/html\n"


def test_tras_rotar_lee_lo_que_quedaba_del_archivo_anterior(tmp_path, monkeypatch):
    activo = tmp_path / "access.log"
    (tmp_path / "archive").mkdir()
    monkeypatch.setattr(log_service, "ACCESS_LOG_PATH", str(activo))
    monkeypatch.setattr(rollup_service, "ACCESS_LOG_PATH", str(activo))
    monkeypatch.setattr(log_service, "_inodo_visto", {})

    activo.write_text(_linea(0) + _linea(1))
    lineas, offset = log_service.read_new_lines(0, "t")
    assert len(lineas) == 2

    with open(activo, "a") as f:                       # llega una línea más...
        f.write(_linea(2))
    activo.rename(tmp_path / "archive" / "access.log-20261225")   # ...y Squid rota antes de la próxima pasada
    activo.write_text(_linea(3) * 50)                  # el nuevo ya es más grande que el offset viejo

    lineas, offset = log_service.read_new_lines(offset, "t")
    assert lineas == [_linea(2).rstrip("\n")] and offset == 0     # antes se perdía
    lineas, _ = log_service.read_new_lines(offset, "t")
    assert len(lineas) == 50


def test_hora_de_los_logs_en_la_zona_configurada(monkeypatch):
    monkeypatch.setattr(log_service, "get_tz", lambda: ZoneInfo("America/Montevideo"))
    e = log_service.parse_line(_linea(0))
    assert e["time"] == "2026-12-23 01:26:40"          # 1798000000 = 04:26:40 UTC; Montevideo es UTC-3


def test_csv_dice_la_zona(monkeypatch):
    from app.routes import logs
    monkeypatch.setattr(timezone_service, "nombre_configurado", lambda: "America/Montevideo")
    assert logs._columna_hora() == "time (America/Montevideo)"
