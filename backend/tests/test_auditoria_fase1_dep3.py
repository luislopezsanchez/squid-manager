"""Auditoría 2026-12-24, DEP-3: el backend ya no puede crear contenedores. Solo toca el de Squid y por nombre; el
puerto publicado lo cambia el servicio de actualización (root)."""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from app.services import update_service as us

RAIZ = Path(__file__).resolve().parents[2]
SQUID = "squidmgr-proxy"


def _permitido(metodo: str, ruta: str) -> bool:
    """Emula las reglas `http-request allow` de docker/socket-proxy.cfg.template."""
    t = (RAIZ / "docker" / "socket-proxy.cfg.template").read_text(encoding="utf-8")
    acls = {n: re.compile(rx.strip('"').replace("${SQUID_CONTAINER}", SQUID), re.I)
            for n, rx in re.findall(r"^\s*acl (\w+) path,url_dec -m reg -i (\S+)$", t, re.M)}
    for met, acl in re.findall(r"^\s*http-request allow if METH_(\w+) (\w+)$", t, re.M):
        if met == metodo and acls[acl].search(ruta):
            return True
    assert re.search(r"^\s*http-request deny$", t, re.M)
    return False


@pytest.mark.parametrize("metodo,ruta,ok", [
    ("GET", "/v1.47/_ping", True),
    ("GET", "/version", True),
    ("GET", f"/v1.47/containers/{SQUID}/json", True),
    ("POST", f"/v1.47/containers/{SQUID}/exec", True),
    ("POST", f"/v1.47/containers/{SQUID}/restart", True),
    ("POST", "/v1.47/exec/" + "a" * 64 + "/start", True),
    ("GET", "/v1.47/exec/" + "a" * 64 + "/json", True),
    # Lo que permitía escalar a root en el anfitrión:
    ("POST", "/v1.47/containers/create", False),
    ("POST", "/v1.47/containers/create?name=x", False),
    ("POST", "/v1.47/containers/squidmgr-updater/exec", False),
    ("POST", "/v1.47/containers/" + "b" * 64 + "/exec", False),   # por id: podría ser cualquier contenedor
    ("POST", f"/v1.47/containers/{SQUID}x/exec", False),
    ("POST", f"/v1.47/containers/{SQUID}/../squidmgr-db/exec", False),
    ("GET", "/v1.47/containers/json", False),
    ("POST", "/v1.47/images/create", False),
    ("POST", "/v1.47/volumes/create", False),
    ("DELETE", f"/v1.47/containers/{SQUID}", False),
    ("POST", "/v1.47/build", False),
])
def test_reglas_del_proxy_del_socket(metodo, ruta, ok):
    assert _permitido(metodo, ruta) is ok


def test_el_runtime_direcciona_squid_por_nombre():
    from app.services.runtime import docker_runtime as dr
    c = dr._PorNombre(attrs={"Id": "f" * 64}, client=None, collection=None)
    assert c.id == dr.settings.SQUID_CONTAINER_NAME


def test_pedir_puerto_queda_pendiente_y_no_se_duplica(tmp_path, monkeypatch):
    monkeypatch.setattr(us, "ESTADO_PATH", tmp_path / ".update_state.json")
    assert us.solicitar_puerto_proxy("3130", forzar=False)[0]
    e = us.leer_estado()["proxy_port"]
    assert (e["port"], e["status"]) == ("3130", "pending")
    primera = e["requested_at"]
    us.solicitar_puerto_proxy("3130", forzar=True)
    assert us.leer_estado()["proxy_port"]["requested_at"] == primera   # ya estaba pendiente
    estado = us.leer_estado(); estado["proxy_port"]["status"] = "ok"; us._escribir_estado(estado)
    us.solicitar_puerto_proxy("3130", forzar=False)
    assert us.leer_estado()["proxy_port"]["status"] == "ok"             # aplicar sin cambios no repite
    us.solicitar_puerto_proxy("3130", forzar=True)
    assert us.leer_estado()["proxy_port"]["status"] == "pending"        # Docker no lo publica: se repite
    assert us.solicitar_puerto_proxy("70000", forzar=True)[0] is False


ENV = "# comentario\nDB_PASS=secreto\nSECRET_KEY=clave larga\n#PROXY_PORT=1\nPROXY_PORT=3128\nWEB_PORT=3000\n"


def _fijar(env: Path, puerto: str):
    s = (RAIZ / "docker-autoupdate-check.sh").read_text(encoding="utf-8")
    funcion = s[s.index("fijar_puerto_en_env() {"):s.index("aplicar_puerto_proxy() {")]
    return subprocess.run(["bash", "-c", f'PY=python3\n{funcion}\nfijar_puerto_en_env "$1" "$2"', "_", str(env), puerto],
                          capture_output=True, text=True)


@pytest.mark.skipif(not shutil.which("bash") or os.name == "nt", reason="necesita bash de Linux")
def test_el_updater_cambia_solo_proxy_port_y_conserva_el_resto(tmp_path):
    env = tmp_path / ".env"
    env.write_text(ENV)
    os.chmod(env, 0o600)
    assert _fijar(env, "3130").returncode == 0
    assert env.read_text() == ENV.replace("\nPROXY_PORT=3128\n", "\nPROXY_PORT=3130\n")
    assert oct(env.stat().st_mode & 0o777) == "0o600"
    _fijar(env, "3130")
    assert env.read_text().count("PROXY_PORT=3130") == 1                # idempotente
    env.write_text("DB_PASS=x\n")
    _fijar(env, "3131")
    assert env.read_text() == "DB_PASS=x\nPROXY_PORT=3131\n"            # la agrega si falta
