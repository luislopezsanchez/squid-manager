"""Servicio de logs: lectura filtrada del access.log de Squid.

El access.log de un proxy en uso llega a cientos de MB. Aquí nunca se carga
entero: se lee desde el final en bloques y se para en cuanto hay suficientes
líneas para responder. La versión anterior lo leía completo en cada petición,
y el dashboard consulta cada pocos segundos.
"""

import io
import re
import time
import logging
import threading
from pathlib import Path
from datetime import datetime

from app.services.timezone_service import get_tz

logger = logging.getLogger(__name__)

ACCESS_LOG_PATH = "/var/log/squid/access.log"

# Tope de líneas que se examinan en una petición. Con filtros activos evita
# recorrer un fichero de 500 MB buscando algo que quizá no está.
MAX_SCAN_LINES = 300_000
# Presupuesto de tiempo de una lectura: pasado esto se devuelve lo encontrado
# y se avisa `truncated`, en vez de dejar al admin mirando un spinner.
_SCAN_BUDGET_S = 3.0
_CHUNK = 256 * 1024

# El visor de logs del panel pide get_logs()+get_log_stats() cada 5s (con los
# mismos filtros mientras el admin no toque nada), y cada llamada escanea
# hasta MAX_SCAN_LINES desde disco: medido en vivo, ~300ms por llamada con un
# access.log de 300.000 líneas. Sin caché, eso son ~600ms de CPU cada 5s solo
# por tener la pestaña abierta -y se multiplica por cada admin que la tenga
# abierta a la vez, aunque miren exactamente lo mismo. Un TTL corto (por
# debajo del intervalo de polling) colapsa esas llamadas repetidas e
# idénticas en una sola lectura real, sin cambiar ningún valor devuelto: un
# cambio de filtro (u otra clave) sigue siendo un cache-miss inmediato.
_CACHE_TTL = 3.0
_cache: dict[tuple, tuple[float, object]] = {}
_cache_lock = threading.Lock()


def _cached(key: tuple, calcular):
    """Devuelve el resultado de `calcular()` cacheado por `_CACHE_TTL` s."""
    now = time.time()
    with _cache_lock:
        entry = _cache.get(key)
        if entry is not None and now - entry[0] < _CACHE_TTL:
            return entry[1]
    resultado = calcular()
    with _cache_lock:
        _cache[key] = (now, resultado)
    return resultado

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


def iter_lines_reverse(path: str, max_lines: int = MAX_SCAN_LINES):
    """Genera las líneas del fichero de la más reciente a la más antigua.

    Lee bloques desde el final, sin cargar el fichero completo en memoria.
    """
    p = Path(path)
    if not p.exists():
        return

    try:
        with open(p, "rb") as f:
            f.seek(0, io.SEEK_END)
            position = f.tell()
            remainder = b""
            produced = 0

            while position > 0 and produced < max_lines:
                read_size = min(_CHUNK, position)
                position -= read_size
                f.seek(position)
                block = f.read(read_size) + remainder
                lines = block.split(b"\n")
                # El primer trozo puede ser una línea partida: se guarda para
                # unirlo con el bloque siguiente.
                remainder = lines.pop(0)

                for raw in reversed(lines):
                    if not raw.strip():
                        continue
                    # Squid escribe LF; un \r final solo aparece si el fichero
                    # se generó o se tocó en Windows (CRLF). Descartarlo aquí
                    # hace que el parser sea indiferente a la plataforma en
                    # vez de dejar un '\r' colgando al final de cada línea.
                    yield raw.rstrip(b"\r").decode("utf-8", errors="replace")
                    produced += 1
                    if produced >= max_lines:
                        return

            if remainder.strip() and produced < max_lines:
                yield remainder.rstrip(b"\r").decode("utf-8", errors="replace")
    except Exception as e:
        logger.error(f"Error leyendo access.log: {e}")


def fin_del_log() -> int:
    """Tamaño actual del access.log: posición inicial de un seguidor sin estado previo (no reprocesa el pasado)."""
    try:
        return Path(ACCESS_LOG_PATH).stat().st_size
    except OSError:
        return 0


# Inode del access.log que vio cada seguidor en su última pasada (auditoría 2026-12-24, DAT-7). Solo en memoria:
# shortcut: tras reiniciar el backend la primera rotación se detecta por tamaño, como antes; persistirlo si hiciera falta.
_inodo_visto: dict[str, int] = {}   # "seguidor:ruta" -> inode


def read_new_lines(offset: int, quien: str = "") -> tuple[list[str], int]:
    """Lee las líneas nuevas del access.log desde `offset` -para un
    seguidor tipo `tail -f` que necesita saber exactamente qué es nuevo
    desde la última pasada (reenvío a syslog, acumulador de cuotas de
    navegación). Si el fichero se rotó (es más chico que el offset
    guardado), se relee desde el principio.

    Compartida entre los dos seguidores en vez de duplicada: los dos
    necesitan exactamente esta misma lógica de "qué es nuevo" y el mismo
    manejo de rotación -tenerla en dos copias es una donde arreglar un bug
    y otra donde no.
    """
    p = Path(ACCESS_LOG_PATH)
    if not p.exists():
        return [], offset

    # Como mucho _MAX_BYTES por pasada (auditoría 2026-12-24, REN-1); la última línea, si está a medio escribir, se
    # deja para la próxima pasada en vez de reenviarla partida.
    from app.services.rollup_service import _leer_lineas_desde, _rotados

    st = p.stat()
    clave = f"{quien}:{p}"
    previo = _inodo_visto.get(clave)
    _inodo_visto[clave] = st.st_ino
    if previo is not None and previo != st.st_ino:
        # Rotó: lo que quedaba por leer del archivo anterior está en el rotado con ese inode (DAT-7: antes se perdía).
        for _, ruta in reversed(_rotados()):
            if not ruta.endswith(".gz") and Path(ruta).stat().st_ino == previo:
                lineas, _ = _leer_lineas_desde(ruta, offset)
                return lineas, 0
        offset = 0
    elif st.st_size < offset:   # truncado en el sitio (copytruncate)
        offset = 0
    return _leer_lineas_desde(str(p), offset)


def parse_line(line: str) -> dict | None:
    """Parsea una línea del access.log de Squid con todos los campos."""
    m = LINE_PATTERN.match(line.strip())
    if not m:
        return None

    url = m.group(8)
    domain = ""
    if url.startswith("http://") or url.startswith("https://"):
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

    status = int(m.group(5))
    action = m.group(4)

    return {
        "timestamp": float(m.group(1)),
        "time": datetime.fromtimestamp(float(m.group(1)), get_tz()).strftime("%Y-%m-%d %H:%M:%S"),  # DAT-8: zona configurada
        "elapsed_ms": int(m.group(2)),
        "client_ip": m.group(3),
        "action": action,
        "status": status,
        "bytes": int(m.group(6)),
        "method": m.group(7),
        "url": url,
        "domain": domain,
        "user": m.group(9) if m.group(9) != "-" else "-",
        "hierarchy": m.group(10),
        "content_type": m.group(11),
        # 407 es «hacen falta credenciales», que también es acceso denegado.
        "denied": status in (401, 403, 407) or "DENIED" in action,
        # La línea original, sin tocar: para exportar en el formato nativo de
        # Squid tal cual lo esperan herramientas externas ya hechas para él
        # (módulo Squid de Splunk/ELK, AWStats, SARG), sin reconstruirla a
        # mano a partir de los campos ya parseados.
        "raw_line": line.strip(),
    }


def _matches(entry: dict, user, status, domain, ip, denied_only) -> bool:
    if denied_only and not entry["denied"]:
        return False
    if user and entry["user"] != user:
        return False
    if status is not None and entry["status"] != status:
        return False
    if domain and domain.lower() not in entry["domain"].lower():
        return False
    if ip and entry["client_ip"] != ip:
        return False
    return True


def filter_entries(
    entries: list[dict],
    user: str | None = None,
    status: int | None = None,
    domain: str | None = None,
    ip: str | None = None,
    denied_only: bool = False,
) -> list[dict]:
    """Aplica los filtros a una lista de entradas ya parseadas."""
    return [e for e in entries if _matches(e, user, status, domain, ip, denied_only)]


def get_logs(
    limit: int = 100,
    offset: int = 0,
    user: str | None = None,
    status: int | None = None,
    domain: str | None = None,
    ip: str | None = None,
    denied_only: bool = False,
    max_scan: int = MAX_SCAN_LINES,
) -> dict:
    """Obtiene logs filtrados con paginación (los más recientes primero).

    Cacheado unos segundos: el visor de logs pide esto mismo, con los mismos
    filtros, cada 5s mientras el admin no cambie nada (ver `_CACHE_TTL`).
    """
    key = ("get_logs", limit, offset, user, status, domain, ip, denied_only, max_scan)
    return _cached(key, lambda: _get_logs_sin_cache(
        limit, offset, user, status, domain, ip, denied_only, max_scan,
    ))


def _get_logs_sin_cache(
    limit: int, offset: int, user, status, domain, ip, denied_only, max_scan,
) -> dict:
    """Se detiene en cuanto tiene la página pedida MÁS una coincidencia
    (prueba de que hay página siguiente): sin filtros son ~limit líneas
    leídas, no 50.000 como antes. Con un filtro raro puede recorrer más, con
    tope de líneas (`max_scan`) y de tiempo (`_SCAN_BUDGET_S`)."""
    page = []
    matched = 0
    scanned = 0
    hasta = offset + limit
    has_more = False
    truncated = False
    t0 = time.time()

    for line in iter_lines_reverse(ACCESS_LOG_PATH, max_scan):
        scanned += 1
        entry = parse_line(line)
        if entry and _matches(entry, user, status, domain, ip, denied_only):
            matched += 1
            if matched > offset and len(page) < limit:
                page.append(entry)
            if matched > hasta:
                has_more = True
                break
        if scanned % 2000 == 0 and time.time() - t0 > _SCAN_BUDGET_S:
            truncated = True
            break
    else:
        truncated = scanned >= max_scan

    return {
        # `total` son las coincidencias contadas hasta cortar, no el total
        # del histórico: junto con `has_more` alcanza para paginar.
        "total": matched,
        "limit": limit,
        "offset": offset,
        "scanned_lines": scanned,
        "has_more": has_more,
        "truncated": truncated,
        "entries": page,
    }


def get_log_stats(max_scan: int = MAX_SCAN_LINES) -> dict:
    """Estadísticas del access.log para los filtros rápidos.

    Cacheado unos segundos, mismo motivo que `get_logs` (ver `_CACHE_TTL`).
    """
    def _calcular():
        try:
            from app.services import rollup_service
            if rollup_service.disponible(86400):
                return rollup_service.opciones_de_filtro(24)
        except Exception as e:
            logger.warning("Opciones de filtro desde rollups fallaron, se lee el log: %s", e)
        return _get_log_stats_sin_cache(min(max_scan, 50_000))

    return _cached(("get_log_stats", max_scan), _calcular)


def _get_log_stats_sin_cache(max_scan: int) -> dict:
    users = set()
    domains = set()
    statuses = set()
    total = 0

    for line in iter_lines_reverse(ACCESS_LOG_PATH, max_scan):
        entry = parse_line(line)
        if not entry:
            continue
        total += 1
        if entry["user"] != "-":
            users.add(entry["user"])
        if entry["domain"] and entry["domain"] != "error:transaction-end-before-headers":
            domains.add(entry["domain"])
        statuses.add(entry["status"])

    return {
        "total_entries": total,
        "truncated": total >= max_scan,
        "users": sorted(users),
        "statuses": sorted(statuses),
        "top_domains": sorted(domains)[:50],
    }


def get_recent_entries(seconds: int, max_scan: int = MAX_SCAN_LINES) -> list[dict]:
    """Entradas de los últimos `seconds` segundos, de más nueva a más antigua.

    Corta en cuanto encuentra una línea anterior al corte: como el fichero se
    recorre hacia atrás, todo lo que queda por detrás es aún más antiguo.
    """
    import time

    cutoff = time.time() - seconds
    entries = []
    for line in iter_lines_reverse(ACCESS_LOG_PATH, max_scan):
        entry = parse_line(line)
        if not entry:
            continue
        if entry["timestamp"] < cutoff:
            break
        entries.append(entry)
    return entries
