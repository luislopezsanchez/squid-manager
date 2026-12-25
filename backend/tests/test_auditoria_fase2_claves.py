"""Auditoría 2026-12-24, SEC-2 (sin DATA_KEY no se arranca) y SEC-3 (contraseña inicial fuera del log y del .env)."""
import logging
import os
from pathlib import Path

import pytest

from app import main
from app.config import settings

RAIZ = Path(__file__).resolve().parents[2]


def test_sin_data_key_no_arranca_en_produccion(monkeypatch):
    monkeypatch.setattr(settings, "DATA_KEY", "")
    monkeypatch.setattr(settings, "DEBUG", False)
    with pytest.raises(SystemExit) as e:
        main.exigir_data_key()
    assert "DATA_KEY" in str(e.value)
    monkeypatch.setattr(settings, "DEBUG", True)
    main.exigir_data_key()                       # en desarrollo solo avisa
    monkeypatch.setattr(settings, "DEBUG", False)
    monkeypatch.setattr(settings, "DATA_KEY", "x" * 64)
    main.exigir_data_key()


def test_contrasena_inicial_en_archivo_600_y_no_en_el_log(monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(settings, "STATE_DIR", str(tmp_path))
    with caplog.at_level(logging.WARNING):
        p = main.guardar_contrasena_inicial("Secreta-123456")
        logging.getLogger("app.main").warning("Contraseña inicial en: %s", p)
    assert p.read_text().strip() == "Secreta-123456"
    assert os.stat(p).st_mode & 0o777 == 0o600
    assert "Secreta-123456" not in caplog.text
    main.borrar_contrasena_inicial()
    assert not p.exists()
    fuente = (RAIZ / "backend/app/main.py").read_text(encoding="utf-8")
    assert 'f"    Contraseña: {password}' not in fuente


def test_instaladores():
    inst = (RAIZ / "install.sh").read_text(encoding="utf-8")
    assert 'docker exec squidmgr-backend cat "$_ARCHIVO_PASS"' in inst
    nativo = (RAIZ / "install-nativo.sh").read_text(encoding="utf-8")
    assert "sed -i '/^ADMIN_INITIAL_PASSWORD=/d'" in nativo
    up = (RAIZ / "upgrade-docker.sh").read_text(encoding="utf-8")
    assert "grep -qE '^DATA_KEY=.+'" in up and "openssl rand -hex 32" in up
