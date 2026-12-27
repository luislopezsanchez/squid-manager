"""Revisión externa 2026-12-25, hallazgos bajos: keytab leído entero, instalador por imágenes sin versión fija ni suma."""
import asyncio
import re
import subprocess
from pathlib import Path

import pytest
from fastapi import HTTPException

RAIZ = Path(__file__).resolve().parents[2]


class _Subida:
    """UploadFile mínimo que registra cuánto se le pide leer."""

    def __init__(self, tam):
        self.tam, self.pedido = tam, None

    async def read(self, n=-1):
        self.pedido = n
        return b"\x05\x02" + b"x" * (self.tam - 2 if n < 0 else min(n, self.tam) - 2)


def test_keytab_grande_se_corta_sin_leerlo_entero():
    from app.routes import kerberos as K
    subida = _Subida(50 * 1024 * 1024)
    with pytest.raises(HTTPException) as e:
        asyncio.run(K.upload_keytab(file=subida, db=None, current_admin=None))
    assert e.value.status_code == 413
    assert 0 < subida.pedido <= K.MAX_KEYTAB_BYTES + 1


def _base_raw(version):
    bloque = re.search(r"^VERSION=.*?^BASE_RAW=.*?$", (RAIZ / "install-imagenes.sh").read_text(encoding="utf-8"),
                       re.S | re.M).group(0)
    r = subprocess.run(["bash", "-c", bloque + '\necho "$BASE_RAW"'], env={"SQUIDMANAGER_VERSION": version, "PATH": "/usr/bin:/bin"},
                       capture_output=True, text=True)
    return r.returncode, r.stdout.strip()


@pytest.mark.skipif(subprocess.run(["which", "bash"], capture_output=True).returncode != 0, reason="sin bash")
def test_el_instalador_baja_los_ficheros_de_la_misma_version_que_las_imagenes():
    base = "https://raw.githubusercontent.com/luislopezsanchez/squid-manager/"
    assert _base_raw("latest") == (0, base + "main")
    assert _base_raw("1.0.15") == (0, base + "v1.0.15")
    assert _base_raw("sha-" + "a" * 40) == (0, base + "a" * 40)
    assert _base_raw("1.0;rm -rf /")[0] != 0


def test_el_instalador_no_recomienda_curl_pipe_bash_y_la_release_publica_sumas():
    for f in ("install-imagenes.sh", "docs/docker-imagenes.md", "README.md", "README.en.md", "README.pt.md"):
        assert not re.search(r"curl[^\n`]*\|\s*(sudo\s+)?bash", (RAIZ / f).read_text(encoding="utf-8")), f
    flujo = (RAIZ / ".github/workflows/publicar-imagenes.yml").read_text(encoding="utf-8")
    assert "sha256sum install-imagenes.sh" in flujo and "gh release upload" in flujo


@pytest.mark.skipif(subprocess.run(["unshare", "-r", "true"], capture_output=True).returncode != 0
                    if subprocess.run(["which", "unshare"], capture_output=True).returncode == 0 else True,
                    reason="sin unshare -r para simular root")
def test_reset_admin_nativo_pasa_el_env_a_python_sin_variables_peligrosas(tmp_path):
    """Regresión de DEP-2: la lista blanca del .env dejaba al backend sin DATABASE_URL en modo nativo."""
    import shutil
    shutil.copy(RAIZ / "reset-admin-password.sh", tmp_path)
    (tmp_path / ".env").write_text('DEPLOY_MODE=native\nDATABASE_URL="postgresql+psycopg://u:p@h/db"\n'
                                   "LD_PRELOAD=/tmp/x.so\nPYTHONPATH=/tmp/x\nBASH_ENV=/tmp/x.sh\n")
    py = tmp_path / "backend" / ".venv" / "bin" / "python3"
    py.parent.mkdir(parents=True)
    py.write_text('#!/bin/sh\nenv | grep -E "^(DATABASE_URL|LD_PRELOAD|PYTHONPATH|BASH_ENV)=" | sort\n')
    py.chmod(0o755)
    r = subprocess.run(["unshare", "-r", "bash", str(tmp_path / "reset-admin-password.sh"), "admin", "x"],
                       capture_output=True, text=True, cwd=tmp_path)
    assert r.stdout.splitlines() == ["DATABASE_URL=postgresql+psycopg://u:p@h/db"], r.stdout + r.stderr
