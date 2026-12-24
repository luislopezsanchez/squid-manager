"""Archivos de estado de los hilos de fondo (posición en el access.log, contadores de red).

Viven en STATE_DIR (Docker: un volumen del usuario del backend) o, sin él, en backend/ (nativo, donde ese
directorio ya es del usuario del servicio). Auditoría 2026-12-24, DAT-1: en Docker se escribían en /app, que es
de root; el error se tragaba y cada pasada de cuotas volvía a sumar el access.log entero.
"""
import json
import logging
import os
from pathlib import Path

from app.config import settings

logger = logging.getLogger(__name__)
_BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
_avisados: set[str] = set()


def ruta(nombre: str) -> Path:
    return (Path(settings.STATE_DIR) if settings.STATE_DIR else _BACKEND_DIR) / nombre


def leer_json(nombre: str):
    """El contenido guardado, o None si no hay estado previo (o no se puede leer)."""
    p = ruta(nombre)
    try:
        return json.loads(p.read_text())
    except FileNotFoundError:
        return None
    except Exception as e:
        logger.warning("No se pudo leer el estado %s: %s", p, e)
        return None


def guardar_json(nombre: str, datos) -> bool:
    """Escritura atómica. Un fallo se registra (una vez por archivo, para no llenar el log cada pocos segundos)."""
    p = ruta(nombre)
    tmp = p.with_name(f"{p.name}.tmp")
    try:
        tmp.write_text(json.dumps(datos))
        os.replace(tmp, p)
        _avisados.discard(nombre)
        return True
    except Exception as e:
        if nombre not in _avisados:
            _avisados.add(nombre)
            logger.error("No se pudo guardar el estado %s (revisa STATE_DIR y sus permisos): %s", p, e)
        return False
