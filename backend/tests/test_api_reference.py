"""docs/api-reference.md cita todas las rutas de la API y ninguna que no exista (auditoría 2026-12-24, DOC-1)."""
import re
from pathlib import Path

from app.main import app

DOC = Path(__file__).resolve().parents[2] / "docs" / "api-reference.md"


def _norm(p):
    return re.sub(r"\{[^}]+\}|<[^>]+>", "{}", p.split("?")[0]).rstrip("/")


def _reales():
    return {(m, _norm(r.path)) for r in app.routes for m in (getattr(r, "methods", None) or [])
            if r.path.startswith("/api") and m not in ("HEAD", "OPTIONS")}


def _documentadas():
    doc = DOC.read_text(encoding="utf-8")
    citas = re.findall(r"^(GET|POST|PUT|PATCH|DELETE) (/api/\S*)", doc, re.M)
    citas += re.findall(r"^\| `(GET|POST|PUT|PATCH|DELETE) (/api/\S+)` \|", doc, re.M)
    docs = {(m, _norm(p)) for m, p in citas}
    # /api/panel/* es la misma API que /api/metrics/* (sección «Las métricas se sirven en dos rutas»)
    return docs | {(m, p.replace("/api/metrics/", "/api/panel/", 1)) for m, p in docs}


def test_todas_las_rutas_estan_documentadas():
    assert sorted(_reales() - _documentadas()) == []


def test_no_se_documentan_rutas_inexistentes():
    sobran = {x for x in _documentadas() - _reales() if not x[1].startswith("/api/panel/")}
    assert sorted(sobran) == []
