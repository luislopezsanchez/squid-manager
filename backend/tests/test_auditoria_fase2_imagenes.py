"""Auditoría 2026-12-24, DEP-8 (superficie de las imágenes) y DEP-9 (X-Forwarded-Proto de un proxy de confianza)."""
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]


def _leer(p):
    return (RAIZ / p).read_text(encoding="utf-8")


def test_imagen_del_backend_sin_compiladores_ni_cli_de_docker():
    d = _leer("backend/Dockerfile")
    final = d[d.rindex("\nFROM "):]                       # la etapa que se publica
    for paquete in ("gcc", "libpq-dev", "gnupg", "docker-ce-cli", "docker-compose-plugin"):
        assert paquete not in final, paquete
    assert "AS deps" in d and "COPY --from=deps /install /usr/local" in final
    assert "--require-hashes" in d


def test_safe_directory_solo_el_proyecto():
    assert "safe.directory '*'" not in _leer("backend/Dockerfile") + _leer("updater/Dockerfile")
    assert 'git config --global safe.directory "$PROJECT_DIR"' in _leer("backend/entrypoint.sh")
    assert 'git config --global safe.directory "$PROJECT_DIR"' in _leer("updater/entrypoint.sh")


def test_dockerignore():
    assert "tests/" in _leer("backend/.dockerignore") and ".coverage" in _leer("backend/.dockerignore")
    assert "node_modules/" in _leer("frontend/.dockerignore")


def test_x_forwarded_proto_solo_de_un_proxy_de_confianza():
    t = _leer("frontend/nginx-servidores.conf.template")
    assert "${PANEL_PROXY_CONFIABLE} 1;" in t and "$proto_cliente" in t
    assert "X-Forwarded-Proto $scheme" not in _leer("frontend/nginx.conf")
    nativo = _leer("install-nativo.sh")
    assert "X-Forwarded-Proto \\$proto_cliente" in nativo and "X-Forwarded-Proto \\$scheme" not in nativo
    assert nativo.count("Permissions-Policy") == 4
