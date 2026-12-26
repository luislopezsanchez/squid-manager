"""Parser de lineas del access.log y resumenes de cache y latencia.
Separado de metrics_service.py (auditoria CAL-1)."""

import re
import logging


logger = logging.getLogger(__name__)


# ============================================
# Parser de access.log (para metadata histórica)
# ============================================
LINE_PATTERN = re.compile(
    r'^(\d+\.\d+)\s+'           # timestamp
    r'(\d+)\s+'                  # elapsed (ms)
    r'(\S+)\s+'                  # client IP
    r'(\S+)/(\d+)\s+'           # action/status
    r'(\d+)\s+'                  # bytes
    r'(\S+)\s+'                  # method
    r'(\S+)\s+'                  # url
    r'(\S+)\s+'                  # user
    r'(\S+)\s+'                  # hierarchy
    r'(\S+)'                     # content type
)


def _parse_log_line(line: str) -> dict | None:
    m = LINE_PATTERN.match(line.strip())
    if not m:
        return None

    url = m.group(8)
    domain = ""
    if url.startswith("error:"):
        # Squid escribe esto como URL cuando la transaccion se corta antes de
        # completarse (ej. "error:transaction-end-before-headers"): no es un
        # sitio real, es un marcador interno de error. Sin este filtro
        # aparecia como si fuera un dominio mas en "Top sitios visitados" y
        # "Top sitios bloqueados".
        domain = ""
    elif url.startswith("http://") or url.startswith("https://"):
        try:
            domain = url.split("/")[2]
        except IndexError:
            domain = url
    elif ":443" in url or ":80" in url:
        domain = url.split(":")[0] if ":" in url else url
    else:
        domain = url

    if domain.startswith("www."):
        domain = domain[4:]

    return {
        "timestamp": float(m.group(1)),
        # Tiempo que tardo la peticion, en ms: ya venia en el log y se
        # descartaba, pero es el mejor indicador de salud del proxy.
        "elapsed_ms": int(m.group(2)),
        "client_ip": m.group(3),
        "action": m.group(4),
        "status": int(m.group(5)),
        "bytes": int(m.group(6)),
        "method": m.group(7),
        "domain": domain,
        "user": m.group(9) if m.group(9) != "-" else None,
        "denied": int(m.group(5)) in (401, 403, 407) or "DENIED" in m.group(4),
        # El propio SquidManager le pega a Squid para leer el Cache Manager
        # (ver cache_manager_service.py) -esa peticion queda igual en
        # access.log que cualquier otra, y sin marcarla aparte ensuciaba
        # "Sitios visitados"/"Top usuarios" con su propio trafico interno
        # (ej. "squidmanager-<hash>:3128" apareciendo como si fuera un sitio
        # que alguien visito). Se detecta por el path, no por client_ip: en
        # Docker el origen es otro contenedor, no localhost, asi que filtrar
        # por IP no lo hubiera atajado en ese modo.
        "interno": "squid-internal-mgr" in url,
    }


# Squid marca cada peticion con el resultado de cache. No todas cuentan:
# los tuneles HTTPS (TCP_TUNNEL) y las denegadas nunca llegan a consultarse,
# asi que se excluyen del ratio en lugar de contarlas como fallo.
_ACIERTOS = ("TCP_HIT", "TCP_MEM_HIT", "TCP_IMS_HIT", "TCP_INM_HIT", "TCP_REFRESH_UNMODIFIED")
_FALLOS = ("TCP_MISS", "TCP_REFRESH_MODIFIED", "TCP_CLIENT_REFRESH_MISS", "TCP_SWAPFAIL_MISS")

# Códigos de política de acceso (401/403/407): get_http_errors() los excluye
# porque ya están cubiertos por "Sitios/usuarios bloqueados" -contarlos ahí
# también duplicaría el mismo dato bajo otro nombre. get_detalle(errors_only=)
# comparte esta misma constante para que "Errores HTTP" y su drill-down
# coincidan siempre en qué cuentan como error real, sin que un cambio en uno
# de los dos lados se desincronice del otro.
_CODIGOS_POLITICA = (401, 403, 407)


def _clasificar_cache(action: str) -> str | None:
    """Devuelve 'hit', 'miss' o None si la peticion no es cacheable."""
    base = action.split("_ABORTED")[0]
    if base in _ACIERTOS:
        return "hit"
    if base in _FALLOS:
        return "miss"
    return None


def _resumen_cache(entries: list[dict]) -> dict:
    """Aciertos, fallos y ratio sobre un conjunto de entradas del log."""
    hits = misses = 0
    bytes_hit = 0
    for e in entries:
        tipo = _clasificar_cache(e["action"])
        if tipo == "hit":
            hits += 1
            bytes_hit += e["bytes"]
        elif tipo == "miss":
            misses += 1
    total = hits + misses
    return {
        "cache_hits": hits,
        "cache_misses": misses,
        # None (y no 0) cuando no hubo nada cacheable: un 0% haria pensar que
        # la cache falla, cuando en realidad no se le pidio nada.
        "cache_hit_ratio": round(hits / total * 100, 1) if total else None,
        "cache_bytes_saved": bytes_hit,
    }


def _resumen_latencia(entries: list[dict]) -> dict:
    """Media, mediana y p95 del tiempo de respuesta, en ms.

    Los tuneles CONNECT (HTTPS) se excluyen: ahi `elapsed_ms` mide cuanto
    estuvo abierta la conexion completa, no cuanto tardo en responder, y
    puede ser de horas. Mezclarlo con el resto arruinaria el promedio.
    """
    valores = sorted(e["elapsed_ms"] for e in entries if e["method"] != "CONNECT")
    if not valores:
        return {"latency_avg_ms": None, "latency_p50_ms": None, "latency_p95_ms": None}

    def percentil(p: float) -> int:
        return valores[min(int(len(valores) * p), len(valores) - 1)]

    return {
        "latency_avg_ms": round(sum(valores) / len(valores)),
        "latency_p50_ms": percentil(0.50),
        "latency_p95_ms": percentil(0.95),
    }
