"""CAL-1: ningún archivo de código pasa de 1000 líneas (auditoría 2026-12-24)."""

from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
LIMITE = 1000


def test_ningun_archivo_de_codigo_pasa_de_mil_lineas():
    carpetas = [RAIZ / "backend" / "app", RAIZ / "frontend" / "src", RAIZ / "squid"]
    grandes = []
    for carpeta in carpetas:
        if not carpeta.is_dir():
            continue
        for f in carpeta.rglob("*"):
            if f.suffix in {".py", ".ts", ".tsx"} and "node_modules" not in f.parts:
                n = sum(1 for _ in f.open(encoding="utf-8", errors="replace"))
                if n > LIMITE:
                    grandes.append(f"{f.relative_to(RAIZ)} ({n})")
    assert not grandes, "Partir estos archivos: " + ", ".join(grandes)
