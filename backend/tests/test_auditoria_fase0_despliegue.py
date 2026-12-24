"""Auditoría 2026-12-24: DEP-1, DEP-2 (caminos a root desde el backend) y DAT-1 (estado de cuotas en Docker)."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from app.config import settings
from app.services import log_service, quota_service
from app.utils import estado

RAIZ = Path(__file__).resolve().parents[2]
CARGADORES = ["backup-database.sh", "reset-admin-password.sh", "restore-database.sh", "upgrade-docker.sh"]


# --- DEP-1 -------------------------------------------------------------------------------------------------------

def test_el_servicio_root_no_usa_el_venv_del_panel():
    s = (RAIZ / "autoupdate-check.sh").read_text(encoding="utf-8")
    codigo = "\n".join(l for l in s.splitlines() if not l.lstrip().startswith("#"))
    assert ".venv" not in codigo
    assert 'PY="/usr/bin/python3"' in codigo


# --- DEP-2 -------------------------------------------------------------------------------------------------------

@pytest.mark.skipif(not shutil.which("bash"), reason="necesita bash")
@pytest.mark.parametrize("script", CARGADORES)
def test_el_env_no_puede_exportar_variables_peligrosas(script, tmp_path):
    s = (RAIZ / script).read_text(encoding="utf-8")
    funcion = re.search(r"^cargar_env_seguro\(\) \{.*?^\}", s, re.S | re.M).group(0)
    env = tmp_path / "env"
    env.write_text("DB_USER=ana\nBASH_ENV=/tmp/x\nPATH=/tmp\nLD_PRELOAD=/tmp/x.so\nPROJECT_DIR=/\nGIT_DIR=/tmp\n")
    salida = subprocess.run(
        ["bash", "-c", funcion + '\ncargar_env_seguro "$1"; echo "$DB_USER|${BASH_ENV-}|${LD_PRELOAD-}|${PROJECT_DIR-}|${GIT_DIR-}"', "_",
         env.as_posix()],
        capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"},
    ).stdout.strip()
    assert salida == "ana||||"


def test_la_actualizacion_usa_el_backup_propiedad_de_root():
    s = (RAIZ / "upgrade-docker.sh").read_text(encoding="utf-8")
    assert "SCRIPT_BACKUP=/usr/local/lib/squidmanager/backup-database.sh" in s
    assert 'chown root:root "$PROJECT_DIR"' in s
    assert '/usr/local/lib/squidmanager/backup-database.sh' in (RAIZ / "install.sh").read_text(encoding="utf-8")


def test_el_backend_no_recibe_el_directorio_del_proyecto():
    s = (RAIZ / "backend" / "entrypoint.sh").read_text(encoding="utf-8")
    assert not re.search(r'^\s*chown \S+ "\$PROJECT_DIR"\s*$', s, re.M)


# --- DAT-1 -------------------------------------------------------------------------------------------------------

@pytest.fixture
def log_y_estado(tmp_path, monkeypatch):
    log = tmp_path / "access.log"
    monkeypatch.setattr(log_service, "ACCESS_LOG_PATH", str(log))
    monkeypatch.setattr(settings, "STATE_DIR", str(tmp_path / "estado"))
    (tmp_path / "estado").mkdir()
    return log


def test_sin_estado_previo_empieza_al_final_y_no_cuenta_dos_veces(log_y_estado):
    log_y_estado.write_text("historico 1\nhistorico 2\n")
    offset = quota_service._load_offset()
    assert offset == log_y_estado.stat().st_size            # no reimputa el pasado
    quota_service._save_offset(offset)                      # lo que hace la primera pasada de _tick

    with log_y_estado.open("a") as f:
        f.write("nueva\n")
    lineas, nuevo = log_service.read_new_lines(quota_service._load_offset())
    quota_service._save_offset(nuevo)
    assert lineas == ["nueva"]
    lineas, _ = log_service.read_new_lines(quota_service._load_offset())
    assert lineas == []                                     # la segunda pasada no vuelve a sumar


def test_un_directorio_sin_permisos_se_registra(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(settings, "STATE_DIR", str(tmp_path / "no-existe"))
    estado._avisados.clear()
    assert estado.guardar_json(".x.json", {"offset": 1}) is False
    assert estado.guardar_json(".x.json", {"offset": 2}) is False
    assert sum("No se pudo guardar el estado" in r.message for r in caplog.records) == 1


def test_compose_monta_un_directorio_de_estado_escribible():
    for nombre in ("docker-compose.yml", "docker-compose.images.yml"):
        s = (RAIZ / nombre).read_text(encoding="utf-8")
        assert "STATE_DIR: /var/lib/squidmanager" in s and "backend-state:/var/lib/squidmanager" in s
