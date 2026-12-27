"""Tests del cambio de alcance de update_service.py: comprobar/aprobar una
actualización ahora funcionan igual en nativo y en Docker -antes,
`aprobar_actualizacion`/`comprobar_actualizacion` rechazaban cualquier cosa
que no fuera DEPLOY_MODE=native. Lo único que sigue siendo exclusivo de
nativo es el "empujón" inmediato vía sudo (no hay sudo hacia el host desde
dentro de un contenedor Docker)."""

import pytest

from app.services import update_service as us


@pytest.fixture(autouse=True)
def _estado_en_tmp(tmp_path, monkeypatch):
    """Nunca tocar el .update_state.json real del checkout -cada test usa
    su propio archivo temporal."""
    monkeypatch.setattr(us, "ESTADO_PATH", tmp_path / ".update_state.json")


def test_comprobar_actualizacion_no_revienta_en_modo_docker(monkeypatch):
    monkeypatch.setattr(us.settings, "DEPLOY_MODE", "docker")
    monkeypatch.setattr(us, "_rama_actual", lambda: "main")
    monkeypatch.setattr(us, "_commit_actual", lambda: "")
    monkeypatch.setattr(us, "_remoto_git", lambda rama: "")  # sin origin legible: se pregunta a GitHub

    class _RespuestaFalsa:
        def raise_for_status(self):
            pass

        def json(self):
            return {"sha": "abc123"}

    class _ClienteFalso:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, **k):
            return _RespuestaFalsa()

    monkeypatch.setattr(us.httpx, "Client", lambda **k: _ClienteFalso())

    # Antes de este cambio, esto lanzaba UpdateServiceError en modo docker.
    estado = us.comprobar_actualizacion()
    assert estado["check"]["remote_commit"] == "abc123"


def test_aprobar_actualizacion_funciona_en_modo_docker(monkeypatch):
    monkeypatch.setattr(us.settings, "DEPLOY_MODE", "docker")
    disparado = []
    monkeypatch.setattr(us, "_disparar_verificacion_inmediata", lambda: disparado.append(True))

    # Antes de este cambio, esto lanzaba UpdateServiceError en modo docker.
    estado = us.aprobar_actualizacion("admin", None)
    assert estado["request"]["approved"] is True
    # Docker no tiene forma de disparar nada hacia el host: nunca se llama.
    assert disparado == []


def test_aprobar_actualizacion_dispara_el_empujon_solo_en_nativo(monkeypatch):
    monkeypatch.setattr(us.settings, "DEPLOY_MODE", "native")
    disparado = []
    monkeypatch.setattr(us, "_disparar_verificacion_inmediata", lambda: disparado.append(True))

    us.aprobar_actualizacion("admin", None)
    assert disparado == [True]


def test_en_docker_el_estado_y_el_git_viven_en_el_proyecto_montado(monkeypatch, tmp_path):
    """En el contenedor el código corre en /app: el estado tiene que ir al proyecto del host
    (PROJECT_DIR) o el temporizador del host nunca lo ve."""
    from app.services import update_service as us
    monkeypatch.setattr(us.settings, "DEPLOY_MODE", "docker")
    monkeypatch.setenv("PROJECT_DIR", str(tmp_path))
    assert us._raiz_proyecto() == tmp_path
    assert us._ruta_estado() == tmp_path / ".update_state.json"
    monkeypatch.setattr(us.settings, "DEPLOY_MODE", "native")
    assert us._ruta_estado() == us.BACKEND_DIR / ".update_state.json"


def test_el_script_docker_lee_el_mismo_archivo_que_escribe_el_backend():
    import pathlib
    sh = (pathlib.Path(__file__).parents[2] / "docker-autoupdate-check.sh")
    if sh.exists():
        assert 'ESTADO="$PROJECT_DIR/.update_state.json"' in sh.read_text()


def test_las_actualizaciones_siguen_la_rama_activa_y_no_main_a_ciegas():
    import pathlib
    raiz = pathlib.Path(__file__).parents[2]
    docker = raiz / "docker-autoupdate-check.sh"
    if docker.exists():
        t = docker.read_text()
        assert 'branch --show-current' in t and 'BRANCH="$RAMA"' in t
    for f in ("upgrade-docker.sh", "upgrade-nativo.sh"):
        p = raiz / f
        if p.exists():
            assert 'branch --show-current' in p.read_text(), f


def _repo(tmp_path):
    """Un origen y un checkout reales de git, como una instalacion nativa."""
    import subprocess
    def git(*a, cwd):
        subprocess.run(["git", "-c", "user.email=e@e", "-c", "user.name=e", *a], cwd=cwd, check=True, capture_output=True)
    origen, local = tmp_path / "origen.git", tmp_path / "local"
    git("init", "-q", "--bare", "-b", "main", str(origen), cwd=tmp_path)
    git("clone", "-q", str(origen), str(local), cwd=tmp_path)
    git("commit", "-q", "--allow-empty", "-m", "1", cwd=local)
    git("push", "-q", "origin", "HEAD:main", cwd=local)
    return git, local


def _sin_github(monkeypatch):
    class _Cliente:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, **k):
            assert "/compare/" in url, "el commit a ofrecer no se pide a GitHub: el origin del checkout responde"
            return type("R", (), {"status_code": 404})()  # la lista de cambios es opcional
    monkeypatch.setattr(us.httpx, "Client", lambda **k: _Cliente())


def test_ofrece_la_punta_del_origin_del_checkout(tmp_path, monkeypatch):
    git, local = _repo(tmp_path)
    monkeypatch.setattr(us, "_raiz_proyecto", lambda: local)
    otro = tmp_path / "otro"
    git("clone", "-q", str(tmp_path / "origen.git"), str(otro), cwd=tmp_path)
    git("commit", "-q", "--allow-empty", "-m", "2", cwd=otro)
    git("push", "-q", "origin", "HEAD:main", cwd=otro)
    nuevo = __import__("subprocess").run(["git", "rev-parse", "HEAD"], cwd=otro, capture_output=True, text=True).stdout.strip()
    _sin_github(monkeypatch)
    check = us.comprobar_actualizacion()["check"]
    assert check["update_available"] is True and check["remote_sha"] == nuevo


def test_una_instalacion_por_delante_del_origin_no_ofrece_volver_atras(tmp_path, monkeypatch):
    git, local = _repo(tmp_path)
    git("commit", "-q", "--allow-empty", "-m", "local, sin publicar", cwd=local)
    monkeypatch.setattr(us, "_raiz_proyecto", lambda: local)
    _sin_github(monkeypatch)
    check = us.comprobar_actualizacion()["check"]
    assert check["update_available"] is False
    monkeypatch.setattr(us, "_disparar_verificacion_inmediata", lambda: None)
    assert us.aprobar_actualizacion("admin", None)["request"]["commit"] is None


@pytest.mark.parametrize("script,var", [("autoupdate-check.sh", "INSTALL_DIR"), ("docker-autoupdate-check.sh", "PROJECT_DIR")])
def test_tras_aplicar_no_se_ofrece_un_remoto_que_ya_esta_instalado(tmp_path, script, var):
    """Tras una actualizacion, el script recalcula update_available: un remote_sha guardado que ya esta en la
    historia instalada no es una actualizacion (si no, al aprobar se volvia a ese commit anterior)."""
    import json
    import re
    import subprocess
    from pathlib import Path
    git, local = _repo(tmp_path)
    viejo = subprocess.run(["git", "rev-parse", "HEAD"], cwd=local, capture_output=True, text=True).stdout.strip()
    git("commit", "-q", "--allow-empty", "-m", "2", cwd=local)
    nuevo = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=local, capture_output=True, text=True).stdout.strip()
    estado = tmp_path / "estado.json"
    estado.write_text(json.dumps({"check": {"remote_commit": viejo[:7], "remote_sha": viejo, "update_available": True,
                                            "commits": [{"sha": viejo[:7]}]}}))
    texto = (Path(__file__).resolve().parents[2] / script).read_text(encoding="utf-8")
    funcion = re.search(r"^actualizar_check_tras_aplicar\(\) \{.*?^\}$", texto, re.S | re.M).group(0)
    r = subprocess.run(["bash", "-c", funcion + f'\nactualizar_check_tras_aplicar {nuevo}'],
                       env={"PY": "python3", "ESTADO": str(estado), var: str(local), "PATH": "/usr/bin:/bin"},
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    check = json.loads(estado.read_text())["check"]
    assert check["update_available"] is False and check["commits"] == []
