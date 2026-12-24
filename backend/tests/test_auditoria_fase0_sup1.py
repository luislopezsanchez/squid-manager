"""Auditoría 2026-12-24, SUP-1: la actualización aprobada aplica exactamente el commit ofrecido, y solo si está
publicado en la rama."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from app.services import update_service as us

RAIZ = Path(__file__).resolve().parents[2]
SHA = "a" * 40


@pytest.fixture(autouse=True)
def _estado_en_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(us, "ESTADO_PATH", tmp_path / ".update_state.json")
    monkeypatch.setattr(us.settings, "DEPLOY_MODE", "docker")


def test_la_aprobacion_fija_el_commit_ofrecido():
    us._escribir_estado({"check": {"update_available": True, "remote_sha": SHA}})
    assert us.aprobar_actualizacion("admin", None)["request"]["commit"] == SHA


def test_sin_actualizacion_ofrecida_no_se_fija_nada():
    us._escribir_estado({"check": {"update_available": False, "remote_sha": SHA}})
    assert us.aprobar_actualizacion("admin", None)["request"]["commit"] is None


def _bloque_destino(script: str) -> str:
    s = (RAIZ / script).read_text(encoding="utf-8")
    return re.search(r'^\s*DESTINO="origin/\$BRANCH"\n.*?DESTINO="\$TARGET_COMMIT"\n\s*fi\n', s, re.S | re.M).group(0)


@pytest.mark.skipif(not shutil.which("git") or not shutil.which("bash"), reason="necesita git y bash")
@pytest.mark.parametrize("script", ["upgrade-docker.sh", "upgrade-nativo.sh"])
def test_solo_se_aplica_un_commit_publicado_en_la_rama(script, tmp_path):
    def git(*a, cwd):
        return subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()

    origen = tmp_path / "origen"
    origen.mkdir()
    git("init", "-q", "-b", "main", cwd=origen)
    for i in (1, 2):
        (origen / "f").write_text(str(i))
        git("add", "f", cwd=origen)
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", f"c{i}", cwd=origen)
    viejo = git("rev-parse", "HEAD~1", cwd=origen)
    copia = tmp_path / "copia"
    git("clone", "-q", str(origen), str(copia), cwd=tmp_path)

    prog = ("set -e\ng() { git \"$@\"; }\nfail() { echo \"$1\" >&2; exit 1; }\nBRANCH=main\n" + _bloque_destino(script)
            + 'echo "$DESTINO"\n')
    def correr(objetivo):
        return subprocess.run(["bash", "-c", prog], cwd=copia, capture_output=True, text=True,
                              env={"PATH": "/usr/bin:/bin", "TARGET_COMMIT": objetivo, "HOME": str(tmp_path)})

    assert correr("").stdout.strip() == "origin/main"
    assert correr(viejo).stdout.strip() == viejo          # el aprobado, aunque la rama ya avanzó
    r = correr("b" * 40)                                   # no publicado en la rama
    assert r.returncode != 0 and "no pertenece" in r.stderr
    assert correr("main; rm -rf /").returncode != 0        # no es un SHA


def test_el_commit_aprobado_viaja_hasta_el_script():
    d = (RAIZ / "docker-autoupdate-check.sh").read_text(encoding="utf-8")
    n = (RAIZ / "autoupdate-check.sh").read_text(encoding="utf-8")
    assert "['target_commit'] = (datos.get('request') or {}).get('commit')" in d
    assert 'TARGET_COMMIT="$COMMIT_OBJETIVO"' in d
    assert '--setenv=TARGET_COMMIT="$COMMIT_OBJETIVO"' in n
    assert 'reset --hard --quiet "$DESTINO"' in (RAIZ / "install-nativo.sh").read_text(encoding="utf-8")
