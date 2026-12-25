"""Auditoría 2026-12-24, SUP-3: dependencias fijadas con hashes, imágenes base por digest y auditoría bloqueante."""
import re
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parents[2]


def _pines(texto):
    return {m[0].lower(): m[1] for m in re.findall(r"^([A-Za-z0-9_.\-]+)(?:\[[^\]]*\])?==([^\s;#\\]+)", texto, re.M)}


def test_el_lock_tiene_hash_y_coincide_con_requirements():
    req = _pines((RAIZ / "backend" / "requirements.txt").read_text(encoding="utf-8"))
    lock_txt = (RAIZ / "backend" / "requirements.lock").read_text(encoding="utf-8")
    lock = _pines(lock_txt)
    for nombre, version in req.items():
        assert lock.get(nombre.replace("_", "-")) == version or lock.get(nombre) == version, nombre
    assert lock_txt.count("==") == lock_txt.count("--hash=sha256:", 0) or all(
        "--hash=sha256:" in bloque for bloque in re.split(r"\n(?=[A-Za-z0-9])", lock_txt) if "==" in bloque)
    assert req["pyasn1"] == "0.6.5"


def test_el_backend_instala_desde_el_lock_con_hashes():
    d = (RAIZ / "backend" / "Dockerfile").read_text(encoding="utf-8")
    assert "pip install --no-cache-dir --require-hashes --prefix=/install -r /tmp/requirements.lock" in d


def test_imagenes_base_por_digest():
    for rel in ("backend/Dockerfile", "frontend/Dockerfile", "squid/Dockerfile", "updater/Dockerfile"):
        for linea in re.findall(r"^FROM (\S+)", (RAIZ / rel).read_text(encoding="utf-8"), re.M):
            assert re.search(r"@sha256:[0-9a-f]{64}$", linea), (rel, linea)
    for rel in ("docker-compose.yml", "docker-compose.images.yml"):
        for nombre, svc in yaml.safe_load((RAIZ / rel).read_text(encoding="utf-8"))["services"].items():
            imagen = svc.get("image", "")
            if imagen and "${SQUIDMANAGER_REGISTRY" not in imagen and "squid-manager" not in imagen:
                assert "@sha256:" in imagen, (rel, nombre, imagen)


def test_node_22_y_auditoria_bloqueante():
    assert "FROM node:22-slim@" in (RAIZ / "frontend" / "Dockerfile").read_text(encoding="utf-8")
    ci = (RAIZ / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert 'node-version: "22"' in ci
    assert "pip-audit --no-deps --disable-pip -r requirements.lock" in ci
    assert "::warning::pip-audit" not in ci
    assert (RAIZ / ".github" / "dependabot.yml").exists()


def test_acciones_fijadas_por_sha_y_publicacion_solo_desde_etiquetas():
    """SUP-4."""
    for p in (RAIZ / ".github" / "workflows").glob("*.yml"):
        for uso in re.findall(r"uses: (\S+)", p.read_text(encoding="utf-8")):
            assert uso.startswith("./") or re.search(r"@[0-9a-f]{40}$", uso), (p.name, uso)
    pub = yaml.safe_load((RAIZ / ".github" / "workflows" / "publicar-imagenes.yml").read_text(encoding="utf-8"))
    assert pub["jobs"]["publicar"]["if"] == "startsWith(github.ref, 'refs/tags/v')"
    pasos = pub["jobs"]["construir"]["steps"]
    assert any("trivy-action" in x.get("uses", "") and x["with"]["exit-code"] == "1" for x in pasos)
