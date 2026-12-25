"""Servicio de métricas: combina contadores del sistema + access.log parsing.

Estrategia híbrida:
- Contadores de red → tráfico REAL en bytes/s (instantáneo, no espera a que termine la transacción)
- access.log → metadata histórica (usuarios, dominios, conexiones con detalle)
- Buffer server-side → histórico de puntos para el gráfico

De dónde salen esos contadores depende del despliegue y lo resuelve el runtime
(`app.services.runtime`): del cgroup del contenedor o del servicio de systemd.
Aquí solo se interpretan, y el formato del texto es el mismo en los dos casos.
"""

import gzip
import re
import time
import logging
import threading
from pathlib import Path
from collections import Counter, defaultdict, deque
from datetime import datetime

from app.services.timezone_service import get_tz
from app.services.runtime import get_runtime

logger = logging.getLogger(__name__)

ACCESS_LOG_PATH = "/var/log/squid/access.log"

# ============================================
# Buffer de network stats (server-side)
# ============================================
_network_buffer = []
_network_buffer_lock = threading.Lock()
_prev_network = {"timestamp": 0, "rx_bytes": 0, "tx_bytes": 0}
_MAX_BUFFER = 120  # 10 minutos a 5s por punto

# ============================================
# "Conectado desde" de los usuarios activos (server-side, en memoria)
# ============================================
# No es una sesion real con logica de corte por inactividad -solo hace cunata
# esta este backend viendo al usuario activo de forma consecutiva, sondeo a
# sondeo. Se actualiza cada vez que se pide el trafico en tiempo real (cada
# 5s con el dashboard abierto y auto-actualizar activado), asi que no hace
# falta releer minutos de access.log en cada ciclo solo para esto -si nadie
# tiene el dashboard abierto, esta cuenta simplemente no avanza (no hay a
# quien mostrarsela), y si el backend reinicia, arranca de cero: el peor caso
# es que un usuario que ya llevaba rato conectado se vea como "recien" una
# vez, no un dato incorrecto grave.
_ultima_vez_activo: dict[str, float] = {}
_conectado_desde: dict[str, float] = {}
_HUECO_MAX_SEGUNDOS = 90  # sin aparecer por mas que esto, la proxima vez cuenta como una conexion nueva
_OLVIDAR_TRAS_SEGUNDOS = _HUECO_MAX_SEGUNDOS * 4


def _actualizar_conectados(activos_ahora: set[str]) -> list[dict]:
    """Actualiza el "conectado desde" y devuelve el detalle para los
    usuarios activos ahora mismo, ordenado del que lleva mas tiempo al que
    acaba de aparecer."""
    ahora = time.time()
    with _network_buffer_lock:
        for user in activos_ahora:
            ultima = _ultima_vez_activo.get(user)
            if ultima is None or (ahora - ultima) > _HUECO_MAX_SEGUNDOS:
                _conectado_desde[user] = ahora
            _ultima_vez_activo[user] = ahora

        # Housekeeping: los que llevan mucho sin aparecer no hace falta
        # seguir recordandolos -sin esto, cualquier usuario que paso una vez
        # por el proxy quedaria en memoria para siempre.
        for user in list(_ultima_vez_activo):
            if ahora - _ultima_vez_activo[user] > _OLVIDAR_TRAS_SEGUNDOS:
                del _ultima_vez_activo[user]
                _conectado_desde.pop(user, None)

        detalle = [
            {"user": user, "conectado_desde_segundos": round(ahora - _conectado_desde[user])}
            for user in activos_ahora
            if user in _conectado_desde
        ]
    detalle.sort(key=lambda d: d["conectado_desde_segundos"], reverse=True)
    return detalle
# Junto al resto del estado operativo del backend (mismo patron que
# update_service.py con .update_state.json), no en /tmp: en el despliegue
# nativo /tmp es compartido con el resto del sistema, y una ruta fija y
# adivinable ahi es el patron que un usuario local sin privilegios podria
# explotar -crear el archivo antes, o dejarlo como enlace simbolico a otro
# archivo escribible por squidmgr- para que el proceso lo sobrescriba.
# Impacto bajo (no son datos sensibles, los errores se tragan), pero el
# patron no conviene repetirlo (auditoria 2026-09-09, hallazgo 05-004).
_STATE_FILE = ".network_state.json"  # dentro de STATE_DIR, ver app/utils/estado.py


def _load_prev_state() -> dict:
    """Carga el estado anterior desde archivo (sobrevive a reloads del backend)."""
    from app.utils import estado

    datos = estado.leer_json(_STATE_FILE)
    return datos if isinstance(datos, dict) else {"timestamp": 0, "rx_bytes": 0, "tx_bytes": 0}


def _save_prev_state(state: dict):
    """Guarda el estado en archivo."""
    from app.utils import estado

    estado.guardar_json(_STATE_FILE, state)


# El cliente de Docker se reutiliza: antes se creaba uno nuevo con from_env()
# en cada peticion (y dos veces por peticion), abriendo una conexion al socket
# cada vez.
_docker_client = None
_docker_client_lock = threading.Lock()

# Las estadisticas del contenedor se cachean unos segundos. El dashboard las
# pide dos veces (trafico y sistema) y antes pagaba el coste entero en cada una.
_stats_cache = {"timestamp": 0.0, "data": None}
_stats_cache_lock = threading.Lock()
_STATS_TTL = 2.0

_EMPTY_STATS = {
    "rx_bytes_per_second": 0,
    "tx_bytes_per_second": 0,
    "rx_total": 0,
    "tx_total": 0,
    "cpu_percent": 0,
    "mem_usage": 0,
    "mem_limit": 0,
    "mem_percent": 0,
    "sampled_at": 0.0,
}


def _get_client():  # pragma: no cover - se conserva por compatibilidad
    """Obsoleto: el acceso a los contadores lo resuelve ahora el runtime."""
    raise RuntimeError(
        "metrics_service ya no habla con Docker directamente; usa get_runtime()"
    )




def _read_container_stats_raw() -> dict:
    """Lee red, memoria y CPU del contenedor Squid en un solo `docker exec`.

    Sustituye a container.stats(stream=False), que tardaba ~1s por llamada: el
    SDK espera dos muestreos del demonio para poder calcular el delta de CPU.
    Aqui se leen los ficheros de cgroup v2 directamente (~0,07s) y el delta se
    calcula con el mismo estado previo que ya se usaba para la red.
    """
    output = get_runtime().read_stats_raw()
    net_part, _, cg_part = output.partition("#CG#")

    # --- red (/proc/net/dev) ---
    ifaces = {}
    for line in net_part.strip().split("\n"):
        stripped = line.strip()
        if ":" not in line or stripped.startswith("Inter") or stripped.startswith("face"):
            continue
        name, _, rest = line.partition(":")
        cols = rest.split()
        if len(cols) >= 9:
            ifaces[name.strip()] = (int(cols[0]), int(cols[8]))

    # Se prefiere la interfaz principal; si no aparece, se suman todas menos lo.
    rx_bytes = tx_bytes = 0
    for preferred in ("eth0", "ens0"):
        if preferred in ifaces:
            rx_bytes, tx_bytes = ifaces[preferred]
            break
    else:
        for name, (rx, tx) in ifaces.items():
            if name != "lo":
                rx_bytes += rx
                tx_bytes += tx

    # --- memoria y CPU (cgroup v2) ---
    mem_usage = mem_limit = cpu_usec = host_mem = inactive_file = 0
    for line in cg_part.strip().split("\n"):
        parts = line.split()
        if len(parts) < 2:
            continue
        key, value = parts[0], parts[1]
        if key == "memcur" and value.isdigit():
            mem_usage = int(value)
        elif key == "memmax" and value.isdigit():
            # "max" significa sin limite; se queda en 0 y se usa la RAM del host.
            mem_limit = int(value)
        elif key == "usage_usec":
            cpu_usec = int(value)
        elif key == "inactive_file" and value.isdigit():
            inactive_file = int(value)
        elif key.startswith("MemTotal"):
            host_mem = int(value) * 1024

    return {
        "rx_bytes": rx_bytes,
        "tx_bytes": tx_bytes,
        # memory.current incluye cache de pagina; `docker stats` descuenta el
        # inactivo para reportar la memoria realmente en uso.
        "mem_usage": max(0, mem_usage - inactive_file),
        "mem_limit": mem_limit,
        "cpu_usec": cpu_usec,
        "host_mem": host_mem,
    }


def _compute_stats() -> dict:
    """Muestra las estadisticas actuales y calcula las tasas contra la anterior."""
    global _prev_network

    if _prev_network["timestamp"] == 0:
        _prev_network = _load_prev_state()

    try:
        raw = _read_container_stats_raw()
    except Exception as e:
        logger.error(f"Error leyendo estadisticas del contenedor Squid: {e}")
        return dict(_EMPTY_STATS)

    now = time.time()
    prev = _prev_network
    delta_time = now - prev["timestamp"] if prev["timestamp"] > 0 else 0

    if delta_time > 0:
        rx_rate = max(0, (raw["rx_bytes"] - prev["rx_bytes"]) / delta_time)
        tx_rate = max(0, (raw["tx_bytes"] - prev["tx_bytes"]) / delta_time)
        # usage_usec es tiempo de CPU acumulado: 100% = un nucleo completo.
        cpu_delta = max(0, raw["cpu_usec"] - prev.get("cpu_usec", 0))
        cpu_percent = round(cpu_delta / 1_000_000 / delta_time * 100, 1)
    else:
        rx_rate = tx_rate = 0
        cpu_percent = 0.0

    _prev_network = {
        "timestamp": now,
        "rx_bytes": raw["rx_bytes"],
        "tx_bytes": raw["tx_bytes"],
        "cpu_usec": raw["cpu_usec"],
    }
    _save_prev_state(_prev_network)

    mem_limit = raw["mem_limit"] or raw["host_mem"]
    mem_usage = raw["mem_usage"]

    return {
        "rx_bytes_per_second": round(rx_rate),
        "tx_bytes_per_second": round(tx_rate),
        "rx_total": raw["rx_bytes"],
        "tx_total": raw["tx_bytes"],
        "cpu_percent": cpu_percent,
        "mem_usage": mem_usage,
        "mem_limit": mem_limit,
        "mem_percent": round(mem_usage / mem_limit * 100, 1) if mem_limit > 0 else 0,
        "sampled_at": now,
    }


def _get_docker_network_stats() -> dict:
    """Estadisticas de red, CPU y RAM del contenedor Squid, cacheadas _STATS_TTL s."""
    with _stats_cache_lock:
        cached = _stats_cache["data"]
        if cached is not None and time.time() - _stats_cache["timestamp"] < _STATS_TTL:
            return cached

    stats = _compute_stats()

    with _stats_cache_lock:
        _stats_cache["timestamp"] = time.time()
        _stats_cache["data"] = stats
    return stats


def _update_network_buffer(extra: dict | None = None) -> dict:
    """Actualiza el buffer de metricas y devuelve el punto actual.

    `extra` trae los contadores derivados del access.log (peticiones,
    denegadas, IPs activas) para que el historico sirva tambien a las
    tarjetas de resumen, no solo al grafico de red.
    """
    stats = _get_docker_network_stats()
    extra = extra or {}
    now = stats.get("sampled_at") or time.time()

    point = {
        "timestamp": now,
        "time": datetime.fromtimestamp(now, get_tz()).strftime("%H:%M:%S"),
        "rx_bytes_per_second": stats["rx_bytes_per_second"],
        "tx_bytes_per_second": stats["tx_bytes_per_second"],
        "rx_total": stats["rx_total"],
        "tx_total": stats["tx_total"],
        "requests": extra.get("requests", 0),
        "denied": extra.get("denied", 0),
        "connections": extra.get("connections", 0),
        "cache_hit_ratio": extra.get("cache_hit_ratio"),
        "mem_percent": stats.get("mem_percent", 0),
        "cpu_percent": stats.get("cpu_percent", 0),
    }

    with _network_buffer_lock:
        # Con la cache, dos llamadas seguidas devuelven la misma muestra: no
        # tiene sentido duplicar el punto en el historico del grafico.
        last = _network_buffer[-1] if _network_buffer else None
        if last is None or point["timestamp"] != last["timestamp"]:
            _network_buffer.append(point)
            if len(_network_buffer) > _MAX_BUFFER:
                _network_buffer.pop(0)
        buffer_copy = list(_network_buffer)

    return {"current": stats, "buffer": buffer_copy}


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


def _rotated_log_files() -> list[str]:
    """Rutas de los access.log ya rotados, del más reciente al más viejo.

    `dateext`/`dateformat -%Y%m%d` (ver squid-logrotate.native) los nombra
    `access.log-YYYYMMDD` o `access.log-YYYYMMDD.gz` -sin comprimir el más
    reciente por `delaycompress`, comprimidos los demás. No incluye el
    activo (`ACCESS_LOG_PATH`), ese lo lee `iter_lines_reverse` aparte.
    """
    archive_dir = Path(ACCESS_LOG_PATH).parent / "archive"
    if not archive_dir.is_dir():
        return []
    candidatos = []
    patron = re.compile(r"^access\.log-(\d{8})(\.gz)?$")
    for p in archive_dir.iterdir():
        m = patron.match(p.name)
        if m:
            candidatos.append((m.group(1), str(p)))
    candidatos.sort(reverse=True)
    return [ruta for _, ruta in candidatos]


def _ts_linea(linea: str) -> float:
    try:
        return float(linea.split(" ", 1)[0])
    except ValueError:
        return 0.0


def _iter_rotated_lines_reverse(max_lines: int, hasta: float | None = None):
    """Líneas de los access.log rotados, más recientes primero, dentro de
    cada archivo también de la última a la primera -mismo orden que
    `iter_lines_reverse` da para el activo, para poder encadenar los dos
    sin alterar el criterio de corte de quien llama.

    De cada archivo se guardan como mucho las últimas `max_lines` líneas no posteriores a `hasta` (quien llama no usa
    más): un rotado de varios GB, o comprimido, ya no se carga entero en memoria (auditoría 2026-12-24, REN-1).
    """
    for ruta in _rotated_log_files():
        try:
            abrir = gzip.open if ruta.endswith(".gz") else open
            with abrir(ruta, "rt", encoding="utf-8", errors="replace") as f:
                lineas = deque((x for x in f if hasta is None or _ts_linea(x) <= hasta), maxlen=max_lines)
        except OSError as e:
            logger.warning(f"No se pudo leer el log rotado {ruta}: {e}")
            continue
        for linea in reversed(lineas):
            yield linea.rstrip("\n")


def _read_last_n_lines(n: int = 1000) -> list[dict]:
    """Últimas n entradas del access.log, de la más antigua a la más reciente.

    Delega en el lector incremental de log_service: antes hacía
    readlines()[-n:], que carga el fichero entero en memoria.
    """
    from app.services.log_service import iter_lines_reverse

    entries = []
    for line in iter_lines_reverse(ACCESS_LOG_PATH, max_lines=n * 3):
        entry = _parse_log_line(line)
        # El propio trafico interno de SquidManager (Cache Manager, ver
        # "interno" en _parse_log_line) se descarta aca -las metricas y
        # rankings de este modulo son sobre trafico real, no sobre el panel
        # consultandose a si mismo. log_service.py (Registros) no filtra
        # esto: ahi si interesa ver todo lo que Squid proceso de verdad.
        if entry and not entry["interno"]:
            entries.append(entry)
        if len(entries) >= n:
            break
    entries.reverse()
    return entries


def _read_recent_logs(seconds: int = 60, max_lines: int = 50_000) -> list[dict]:
    """Entradas de los últimos `seconds` segundos.

    `max_lines` es el mismo tope de seguridad que ya usa log_service para
    cualquier lectura por ventana de tiempo: en un proxy con muchísimo
    tráfico, una ventana grande (7 días) podría en teoría necesitar escanear
    más lineas de las que conviene leer en una sola petición del panel -se
    sube el tope segun la ventana pedida (ver _read_window), no de forma
    ilimitada.

    Bug real encontrado el 2026-09-24: con rotación diaria (ver
    squid-logrotate.native), `access.log` activo casi nunca tiene más de
    ~24-36h de datos -pedir "7d" o "30d" agotaba el archivo activo sin
    llegar nunca al corte, y la función devolvía en silencio solo ese día
    largo, como si fuera la ventana completa pedida. Ahora, si el activo se
    termina sin llegar al corte, sigue leyendo los rotados (más recientes
    primero) hasta cubrir la ventana real o quedarse sin archivos.
    """
    from app.services.log_service import iter_lines_reverse

    now = time.time()
    cutoff = now - seconds
    entries = []

    def _consumir(lineas) -> bool:
        """Agrega entradas hasta el corte o el tope. Devuelve True si llegó
        al corte (no hace falta seguir con archivos más viejos)."""
        for line in lineas:
            entry = _parse_log_line(line)
            if not entry or entry["interno"]:  # ver nota en _read_last_n_lines
                continue
            if entry["timestamp"] < cutoff:
                return True
            entries.append(entry)
            if len(entries) >= max_lines:
                return True
        return False

    llego_al_corte = _consumir(iter_lines_reverse(ACCESS_LOG_PATH, max_lines=max_lines))
    if not llego_al_corte:
        _consumir(_iter_rotated_lines_reverse(max_lines))

    entries.reverse()
    return entries


# Ventanas de tiempo que ofrece el filtro global de Actividad de red. `None`
# es el comportamiento historico (ultimas 1000 peticiones, sin importar
# cuando ocurrieron) -se mantiene como opcion para no romper get_dashboard()
# ni ningun otro llamador que no pase ventana.
VENTANAS_SEGUNDOS = {"1h": 3600, "24h": 86400, "7d": 7 * 86400, "30d": 30 * 86400}


def _read_window(seconds: int | None) -> list[dict]:
    """Últimas 1000 peticiones (sin filtro) o todas las de una ventana de
    tiempo real -ver VENTANAS_SEGUNDOS. El tope de escaneo sube con la
    ventana: 7 días de un proxy con mucho trafico puede tener mas de 50.000
    lineas antes de llegar al corte real."""
    if seconds is None:
        return _read_last_n_lines(1000)
    tope = 50_000 if seconds <= 3600 else 150_000 if seconds <= 86400 else 400_000
    return _read_recent_logs(seconds, max_lines=tope)


def _read_rango(desde: float, hasta: float, max_lines: int = 400_000) -> list[dict]:
    """Entradas del log con timestamp en [desde, hasta], de la más vieja a
    la más nueva -mismo orden que devuelve _read_window.

    A diferencia de _read_recent_logs (ventana relativa a "ahora"), un
    rango libre puede caer enteramente en el pasado (ej. "la semana antes
    de la anterior"), así que no puede asumir que el archivo activo
    alcanza: recorre el activo y, si hace falta, sigue en los rotados
    -mismo mecanismo que _read_recent_logs usa para 7d/30d- hasta cubrir
    "desde" o quedarse sin archivos. Si "hasta" ya quedó completamente
    atrás (un rango viejo), las líneas del activo/rotados más recientes se
    descartan sin agregarse, pero igual hay que pasarlas para llegar a las
    que sí importan.
    """
    from app.services.log_service import iter_lines_reverse

    entries = []

    def _consumir(lineas) -> bool:
        """Agrega las entradas dentro de [desde, hasta]. Devuelve True si
        ya se puede parar -se pasó de "desde", o se llegó al tope-."""
        for line in lineas:
            entry = _parse_log_line(line)
            if not entry or entry["interno"]:
                continue
            if entry["timestamp"] < desde:
                return True
            if entry["timestamp"] <= hasta:
                entries.append(entry)
                if len(entries) >= max_lines:
                    return True
        return False

    llego_al_corte = _consumir(iter_lines_reverse(ACCESS_LOG_PATH, max_lines=max_lines))
    if not llego_al_corte:
        _consumir(_iter_rotated_lines_reverse(max_lines, hasta))

    entries.reverse()
    return entries


def _con_rollup(fn, seconds, desde, hasta, *args):
    """Intenta responder desde los agregados por hora (rollup_service) para
    ventanas de más de 1h o rangos libres. None = usar el camino de siempre
    (leer el log): ventana corta, agregados aún sin construir, o error."""
    from app.services import rollup_service
    try:
        if rollup_service.disponible(seconds, desde, hasta):
            return fn(*args, seconds, desde, hasta)
    except Exception as e:
        logger.warning("Rollup no disponible para %s, se lee el log: %s", getattr(fn, "__name__", fn), e)
    return None


def _entradas(seconds: int | None = None, desde: float | None = None, hasta: float | None = None) -> list[dict]:
    """Punto único de lectura para los reportes: ventana relativa
    (_read_window) o rango absoluto (_read_rango) cuando se pasan ambos
    extremos -desde/hasta siempre ganan si están presentes, ventana queda
    como el modo por defecto que ya usaban todos los llamadores."""
    if desde is not None and hasta is not None:
        return _read_rango(desde, hasta)
    return _read_window(seconds)


# ============================================
# API pública
# ============================================

def get_realtime_traffic() -> dict:
    """Tráfico REAL en tiempo real desde Docker network stats."""
    # El log se lee primero para que sus contadores entren en el mismo punto
    # del historico que la muestra de red.
    log_entries = _read_recent_logs(60)
    active_ips = list(set(e["client_ip"] for e in log_entries))
    denied_60s = sum(1 for e in log_entries if e["denied"])

    cache = _resumen_cache(log_entries)
    latencia = _resumen_latencia(log_entries)

    net = _update_network_buffer({
        "requests": len(log_entries),
        "denied": denied_60s,
        "connections": len(active_ips),
        "cache_hit_ratio": cache["cache_hit_ratio"],
    })
    current = net["current"]

    # Calcular promedio de los últimos puntos del buffer
    buffer = net["buffer"]
    recent = buffer[-12:] if len(buffer) >= 12 else buffer  # últimos 60s
    avg_rx = sum(p["rx_bytes_per_second"] for p in recent) / len(recent) if recent else 0
    avg_tx = sum(p["tx_bytes_per_second"] for p in recent) / len(recent) if recent else 0

    # Distribucion de codigos HTTP en los ultimos 60s: 2xx, 3xx, 4xx, 5xx.
    # No distingue 401/403/407 (bloqueos de politica) de otros 4xx: eso ya
    # esta en "Top sitios bloqueados". Esto es para ver de un vistazo si
    # hay muchos errores de servidor (5xx) o redirecciones (3xx).
    http_codes = {"2xx": 0, "3xx": 0, "4xx": 0, "5xx": 0, "other": 0}
    for e in log_entries:
        code = e["status"]
        if 200 <= code < 300:
            http_codes["2xx"] += 1
        elif 300 <= code < 400:
            http_codes["3xx"] += 1
        elif 400 <= code < 500:
            http_codes["4xx"] += 1
        elif 500 <= code < 600:
            http_codes["5xx"] += 1
        else:
            http_codes["other"] += 1

    # RPM: tasa normalizada de peticiones por minuto. total_requests_60s es
    # el conteo de los ultimos 60 segundos, asi que RPM = ese conteo (ya es
    # por minuto). Se redondea a 1 decimal.
    rpm = round(len(log_entries), 1)

    active_users = list(set(e["user"] for e in log_entries if e["user"]))

    return {
        "rx_bytes_per_second": current["rx_bytes_per_second"],
        "tx_bytes_per_second": current["tx_bytes_per_second"],
        "total_bytes_per_second": current["rx_bytes_per_second"] + current["tx_bytes_per_second"],
        "rx_avg_60s": round(avg_rx),
        "tx_avg_60s": round(avg_tx),
        "rx_total": current["rx_total"],
        "tx_total": current["tx_total"],
        # De access.log (metadata)
        "total_requests_60s": len(log_entries),
        "denied_requests_60s": denied_60s,
        "requests_per_minute": rpm,
        "http_codes": http_codes,
        **cache,
        **latencia,
        "active_ips": active_ips[:20],
        "active_users": active_users,
        "active_users_detalle": _actualizar_conectados(set(active_users)),
    }


def get_traffic_timeline() -> list[dict]:
    """Timeline del buffer de network stats para el gráfico (últimos 5 min)."""
    with _network_buffer_lock:
        buffer = list(_network_buffer)

    # Devolver últimos 5 minutos (60 puntos a 5s)
    return [
        {
            "time": p["time"],
            "timestamp": p["timestamp"],
            "rx_bytes": p["rx_bytes_per_second"],
            "tx_bytes": p["tx_bytes_per_second"],
            "total_bytes": p["rx_bytes_per_second"] + p["tx_bytes_per_second"],
            "requests": p.get("requests", 0),
            "denied": p.get("denied", 0),
            "connections": p.get("connections", 0),
            "cache_hit_ratio": p.get("cache_hit_ratio"),
            "mem_percent": p.get("mem_percent", 0),
        }
        for p in buffer[-60:]
    ]


def get_system_metrics() -> dict:
    """Métricas del sistema desde Docker stats + /proc."""
    net = _get_docker_network_stats()

    metrics = {
        "cpu": {"percent": net["cpu_percent"]},
        "memory": {
            "used": net["mem_usage"],
            "total": net["mem_limit"],
            "percent": net["mem_percent"],
        },
        "disk": {},
    }

    # Fallback a /proc si Docker stats no funcionó
    if net["mem_limit"] == 0:
        try:
            with open("/proc/meminfo", "r") as f:
                meminfo = {}
                for line in f:
                    parts = line.split(":")
                    if len(parts) == 2:
                        meminfo[parts[0].strip()] = int(parts[1].strip().split()[0]) * 1024
                total = meminfo.get("MemTotal", 0)
                available = meminfo.get("MemAvailable", 0)
                metrics["memory"] = {
                    "total": total,
                    "used": total - available,
                    "percent": round((total - available) / total * 100, 1) if total > 0 else 0,
                }
        except Exception as e:
            logger.debug("No se pudo leer la memoria: %s", e)

    try:
        with open("/proc/loadavg", "r") as f:
            parts = f.read().split()
            metrics["cpu"]["load_1"] = float(parts[0])
            metrics["cpu"]["load_5"] = float(parts[1])
            metrics["cpu"]["load_15"] = float(parts[2])
    except Exception as e:
        logger.debug("No se pudo leer la carga del sistema: %s", e)

    try:
        import shutil
        usage = shutil.disk_usage("/var/spool/squid")
        metrics["disk"] = {
            "total": usage.total,
            "used": usage.used,
            "free": usage.free,
            "percent": round(usage.used / usage.total * 100, 1) if usage.total > 0 else 0,
        }
    except Exception as e:
        logger.debug("No se pudo leer el uso de disco: %s", e)

    # SWAP del sistema: si el servidor swapea, el proxy se arruina. Se lee
    # de /proc/meminfo igual que la RAM -- SwapTotal y SwapFree.
    try:
        with open("/proc/meminfo", "r") as f:
            swapinfo = {}
            for line in f:
                parts = line.split(":")
                if len(parts) == 2:
                    key = parts[0].strip()
                    if key in ("SwapTotal", "SwapFree"):
                        swapinfo[key] = int(parts[1].strip().split()[0]) * 1024
            swap_total = swapinfo.get("SwapTotal", 0)
            swap_free = swapinfo.get("SwapFree", 0)
            swap_used = swap_total - swap_free
            metrics["swap"] = {
                "total": swap_total,
                "used": swap_used,
                "free": swap_free,
                "percent": round(swap_used / swap_total * 100, 1) if swap_total > 0 else 0,
            }
    except Exception:
        metrics["swap"] = {"total": 0, "used": 0, "free": 0, "percent": 0}

    return metrics


def get_top_users(
    limit: int = 10, seconds: int | None = None, sort_by: str = "bytes",
    desde: float | None = None, hasta: float | None = None,
) -> list[dict]:
    """Top usuarios por bytes o por cantidad de peticiones -no son lo mismo:
    pocas peticiones pueden pesar mucho (una descarga grande) y muchas
    peticiones pueden pesar poco (navegación normal). Antes se pedia siempre
    "top por bytes" y el toggle Datos/Peticiones del frontend solo cambiaba
    que numero mostrar, sin volver a ordenar -el ranking quedaba fijo por
    bytes aunque se mirara "por peticiones", y ademas un usuario con muchas
    peticiones pero pocos bytes podia quedar afuera del top directamente.
    Reportado en vivo por el usuario, 2026-09-12.

    desde/hasta (timestamps unix): rango de fechas libre, alternativa a
    `seconds` para cuando el admin elige "Personalizado" en vez de una
    ventana relativa -ver _entradas().
    """
    from app.services import rollup_service
    r = _con_rollup(rollup_service.top_users, seconds, desde, hasta, limit, sort_by)
    if r is not None:
        return r
    entries = _entradas(seconds, desde, hasta)
    user_bytes = defaultdict(int)
    user_requests = defaultdict(int)
    for e in entries:
        if e["user"]:
            user_bytes[e["user"]] += e["bytes"]
            user_requests[e["user"]] += 1

    metrica = user_requests if sort_by == "requests" else user_bytes
    return [
        {"user": u, "bytes": user_bytes[u], "requests": user_requests[u]}
        for u, _ in sorted(metrica.items(), key=lambda x: x[1], reverse=True)[:limit]
    ]


def get_totales_actividad(
    seconds: int | None = None, desde: float | None = None, hasta: float | None = None,
) -> dict:
    """Totales reales (todos los usuarios/dominios, no solo el top N) para
    la ventana pedida -Actividad de red los usa para el % de concentración
    y el "Total" junto al anillo: antes ese número sumaba solo las filas del
    top 10 visible, y con más de 10 usuarios/dominios reales el "Total"
    mostrado no era el total de verdad. Reportado en vivo por el usuario,
    2026-09-12.
    """
    from app.services import rollup_service
    r = _con_rollup(rollup_service.totales_actividad, seconds, desde, hasta)
    if r is not None:
        return r
    entries = _entradas(seconds, desde, hasta)

    usuarios_bytes = usuarios_requests = 0
    usuarios_vistos: set[str] = set()
    dominios_requests = dominios_bytes = 0
    dominios_vistos: set[str] = set()
    dominios_bloqueados_requests = 0
    dominios_bloqueados_vistos: set[str] = set()
    bloqueos_totales = 0

    for e in entries:
        if e["user"]:
            usuarios_bytes += e["bytes"]
            usuarios_requests += 1
            usuarios_vistos.add(e["user"])
        if e["domain"]:
            dominios_requests += 1
            dominios_bytes += e["bytes"]
            dominios_vistos.add(e["domain"])
        if e["denied"]:
            bloqueos_totales += 1
            if e["domain"]:
                dominios_bloqueados_requests += 1
                dominios_bloqueados_vistos.add(e["domain"])

    return {
        "usuarios": {"count": len(usuarios_vistos), "bytes": usuarios_bytes, "requests": usuarios_requests},
        "dominios": {"count": len(dominios_vistos), "requests": dominios_requests, "bytes": dominios_bytes},
        "dominios_bloqueados": {"count": len(dominios_bloqueados_vistos), "requests": dominios_bloqueados_requests},
        # Igual al total de get_top_blocked_users (con_usuario + anonimos),
        # pero sin necesitar cruzar contra la BD -acá solo hace falta el numero.
        "usuarios_bloqueados_requests": bloqueos_totales,
    }


def get_top_blocked_users(
    limit: int = 10, db=None, seconds: int | None = None,
    desde: float | None = None, hasta: float | None = None,
) -> dict:
    """Usuarios con mas peticiones denegadas: quien choca mas con la politica.

    Complementa a "top sitios bloqueados", que dice que se bloquea pero no
    quien. IMPORTANTE: esto cuenta peticiones denegadas (407/403), que no es
    lo mismo que "cuenta deshabilitada". Una peticion puede denegarse por
    credenciales viejas cacheadas en el navegador, por una politica de grupo,
    o porque la cuenta esta deshabilitada de verdad en Usuarios — son cosas
    distintas. Por eso, si se pasa una sesion de BD, cada usuario de la lista
    se cruza contra su estado real (local o LDAP) para no dejar la duda.

    La mayoria de las peticiones denegadas de un navegador real son ruido de
    fondo (telemetria, sondas de conectividad) que nunca llega a mandar
    credenciales, asi que se informa aparte cuantos bloqueos quedaron sin
    usuario para que la diferencia con "top sitios bloqueados" no se lea
    como un fallo de esta tarjeta.
    """
    from app.services import rollup_service
    ru = _con_rollup(rollup_service.top_blocked_users, seconds, desde, hasta, limit)
    if ru is not None:
        top, anonimos = ru
    else:
        denegadas = [e for e in _entradas(seconds, desde, hasta) if e["denied"]]
        con_usuario = [e for e in denegadas if e["user"]]
        conteo = Counter(e["user"] for e in con_usuario)
        top = conteo.most_common(limit)
        anonimos = len(denegadas) - len(con_usuario)

    account_status: dict[str, str] = {}
    if db is not None and top:
        from app.models.proxy_user import ProxyUser
        from app.models.ldap_user import LdapUser

        nombres = [u for u, _ in top]
        for pu in db.query(ProxyUser).filter(ProxyUser.username.in_(nombres)).all():
            account_status[pu.username] = "enabled" if pu.enabled else "disabled"
        for lu in db.query(LdapUser).filter(LdapUser.username.in_(nombres)).all():
            # Si el mismo nombre existe local y LDAP (no deberia, pero por las
            # dudas) se prioriza el estado local, que es el que de verdad usa
            # Squid para autenticar via htpasswd.
            account_status.setdefault(lu.username, "enabled" if lu.enabled else "disabled")

    return {
        "users": [
            {
                "user": u,
                "blocked_requests": c,
                # "disabled" = la cuenta esta apagada en Usuarios (bloqueo real).
                # "enabled" = la cuenta sigue activa; los 407/403 son por otra
                # causa (credenciales viejas, politica de grupo, etc).
                # "unknown" = no se cruzo contra la BD, o el usuario no existe
                # como cuenta local ni LDAP (p.ej. se borro despues).
                "account_status": account_status.get(u, "unknown"),
            }
            for u, c in top
        ],
        "anonymous_blocked": anonimos,
    }


def get_top_domains(
    limit: int = 10, denied_only: bool = False, seconds: int | None = None,
    sort_by: str = "requests",
    desde: float | None = None, hasta: float | None = None,
) -> list[dict]:
    """Top dominios por número de peticiones o por bytes transferidos.

    Antes ordenaba siempre por peticiones aunque el dato de bytes por
    dominio ya se calculaba acá mismo (`domain_bytes`) -el frontend lo
    mostraba pero no lo usaba para ordenar. Un dominio con pocas peticiones
    pero descargas grandes (un instalador, un backup) podía quedar afuera
    del top por peticiones sin que hubiera forma de verlo ordenado por lo
    que de verdad importa en ese caso: cuánto tráfico generó. Mismo criterio
    que ya tiene get_top_users con su `sort_by`.
    """
    from app.services import rollup_service
    r = _con_rollup(rollup_service.top_domains, seconds, desde, hasta, limit, denied_only, sort_by)
    if r is not None:
        return r
    entries = _entradas(seconds, desde, hasta)
    if denied_only:
        entries = [e for e in entries if e["denied"]]
    domain_count = Counter(e["domain"] for e in entries if e["domain"])
    domain_bytes = defaultdict(int)
    for e in entries:
        if e["domain"]:
            domain_bytes[e["domain"]] += e["bytes"]

    metrica = domain_bytes if sort_by == "bytes" else domain_count
    return [
        {"domain": d, "requests": domain_count[d], "bytes": domain_bytes[d]}
        for d, _ in sorted(metrica.items(), key=lambda x: x[1], reverse=True)[:limit]
    ]


def get_ips_compartidas(
    limit: int = 10, seconds: int | None = None,
    desde: float | None = None, hasta: float | None = None,
) -> list[dict]:
    """IPs que generaron tráfico con más de un usuario autenticado distinto.

    Señal de seguridad, no un veredicto: una IP con varios usuarios puede
    ser un equipo compartido de verdad (una sala, un kiosco) o credenciales
    que circulan entre personas -esa lectura la hace el admin, acá solo se
    saca a la luz dónde pasa, algo que hoy no se puede ver de ningún otro
    lado del panel sin repasar el access.log a mano. No cuenta el tráfico
    sin usuario (ruido de fondo del navegador): eso es la norma, no una
    señal de nada.
    """
    from app.services import rollup_service
    r = _con_rollup(rollup_service.ips_compartidas, seconds, desde, hasta, limit)
    if r is not None:
        return r
    entries = _entradas(seconds, desde, hasta)
    usuarios_por_ip: dict[str, set[str]] = defaultdict(set)
    requests_por_ip: dict[str, int] = defaultdict(int)
    for e in entries:
        if e["user"]:
            usuarios_por_ip[e["client_ip"]].add(e["user"])
            requests_por_ip[e["client_ip"]] += 1

    compartidas = [
        {"ip": ip, "usuarios": sorted(usuarios), "requests": requests_por_ip[ip]}
        for ip, usuarios in usuarios_por_ip.items()
        if len(usuarios) >= 2
    ]
    compartidas.sort(key=lambda x: (len(x["usuarios"]), x["requests"]), reverse=True)
    return compartidas[:limit]


def get_latencia(limit: int = 10, seconds: int | None = None) -> dict:
    """Latencia general y por dominio, sobre la ventana pedida (ver _read_window).

    CONNECT (túneles HTTPS) se excluye tanto del promedio general (ver
    _resumen_latencia) como de la latencia por dominio: ahí `elapsed_ms`
    mide cuánto duró la conexión abierta, no cuánto tardó en responder.
    """
    from app.services import rollup_service
    r = _con_rollup(rollup_service.latencia, seconds, None, None, limit)
    if r is not None:
        return r
    entries = _read_window(seconds)
    resumen = _resumen_latencia(entries)

    por_dominio: dict[str, list[int]] = defaultdict(list)
    for e in entries:
        if e["method"] != "CONNECT" and e["domain"]:
            por_dominio[e["domain"]].append(e["elapsed_ms"])

    # Solo dominios con una muestra mínima: un único pedido lento no dice
    # nada sobre "el sitio es lento", puede ser ruido de una sola petición.
    MUESTRA_MINIMA = 3
    dominios = [
        {"domain": d, "avg_ms": round(sum(v) / len(v)), "samples": len(v)}
        for d, v in por_dominio.items() if len(v) >= MUESTRA_MINIMA
    ]
    dominios.sort(key=lambda x: x["avg_ms"], reverse=True)

    return {**resumen, "domains": dominios[:limit]}


def get_http_errors(limit: int = 10, seconds: int | None = None) -> dict:
    """Códigos de error HTTP más frecuentes y qué dominios los generan.

    No cuenta 401/403/407: ya están cubiertos por "Sitios/usuarios
    bloqueados" -contarlos acá duplicaría el mismo dato bajo otro nombre.
    Esto es para fallos reales del lado del servidor/red (502, 504, 500...)
    o recursos que no existen (404): la señal de "algo está roto", no de
    política de acceso.

    "total" ya es el total REAL (todos los errores de la ventana, no solo
    los de los dominios/codigos que entran en el top `limit`) -a diferencia
    del "Total" que tenia Actividad de Red antes de corregirlo, acá nunca
    hubo ese bug: se cuenta sobre `errores` completo, no sobre el top
    recortado.
    """
    from app.services import rollup_service
    r = _con_rollup(rollup_service.errores_http, seconds, None, None, limit)
    if r is not None:
        return r
    entries = _read_window(seconds)
    errores = [e for e in entries if e["status"] >= 400 and e["status"] not in _CODIGOS_POLITICA]

    por_codigo = Counter(e["status"] for e in errores)
    por_dominio = Counter(e["domain"] for e in errores if e["domain"])

    return {
        "total": len(errores),
        "by_code": [{"code": c, "count": n} for c, n in por_codigo.most_common(limit)],
        "by_domain": [{"domain": d, "count": n} for d, n in por_dominio.most_common(limit)],
    }


def get_recent_connections(limit: int = 20) -> list[dict]:
    entries = _read_last_n_lines(limit * 3)
    recent = entries[-limit:]
    return [
        {
            "time": datetime.fromtimestamp(e["timestamp"], get_tz()).strftime("%H:%M:%S"),
            "ip": e["client_ip"],
            "user": e["user"] or "-",
            "method": e["method"],
            "domain": e["domain"],
            "status": e["status"],
            "bytes": e["bytes"],
            "denied": e["denied"],
        }
        for e in reversed(recent)
    ]


def get_detalle(
    user: str | None = None, domain: str | None = None, seconds: int | None = None,
    limit: int = 50, denied_only: bool = False, errors_only: bool = False,
) -> list[dict]:
    """Detalle de peticiones de un usuario o dominio puntual (drill-down).

    Complementa a los rankings (top usuarios/dominios): ahi solo se ve el
    numero agregado, aca se ve QUE URLs concretas explican ese numero -la
    pregunta que sigue naturalmente a "quien consume mas" o "que se
    bloquea mas". Requiere exactamente uno de `user`/`domain`, no los dos:
    cruzarlos no aporta mas que filtrar por uno solo, y complica la firma
    para el caso de uso real (clic en UNA fila de UN ranking).

    `denied_only`: el drill-down desde "Usuarios con mas bloqueos" o "Sitios
    bloqueados" tiene que mostrar justamente eso -bloqueos-, no las ultimas
    N peticiones de esa persona/dominio sin filtrar (que en la practica son
    casi todas 200: los bloqueos, aunque muchos, siguen siendo una fraccion
    del trafico total de alguien que SI navega). Sin este filtro el detalle
    contradecia al ranking que lo abria -reportado en vivo, 2026-09-25.

    `errors_only`: mismo problema, mismo dia, pero desde "Errores HTTP" →
    "Por dominio": ese ranking cuenta fallos reales (ver get_http_errors,
    misma _CODIGOS_POLITICA), y el drill-down debe mostrar esos fallos, no
    el trafico general de un dominio que puede tener mucho mas trafico
    bueno que malo.
    """
    entries = _read_window(seconds)
    if user:
        entries = [e for e in entries if e["user"] == user]
    if domain:
        entries = [e for e in entries if e["domain"] == domain]
    if denied_only:
        entries = [e for e in entries if e["denied"]]
    if errors_only:
        entries = [e for e in entries if e["status"] >= 400 and e["status"] not in _CODIGOS_POLITICA]

    entries = entries[-limit:]
    return [
        {
            "time": datetime.fromtimestamp(e["timestamp"], get_tz()).strftime("%Y-%m-%d %H:%M:%S"),
            "user": e["user"] or "-",
            "domain": e["domain"],
            "method": e["method"],
            "status": e["status"],
            "bytes": e["bytes"],
            "elapsed_ms": e["elapsed_ms"],
            "denied": e["denied"],
        }
        for e in reversed(entries)
    ]


def _repartir_serie(serie: list[dict], buckets: int) -> list[dict]:
    """Reparte una serie por hora en `buckets` partes iguales del rango real
    (mismo criterio que get_tendencia_trafico con datos crudos)."""
    if not serie:
        return []
    ts_min = serie[0]["timestamp"]
    ts_max = serie[-1]["timestamp"] + 3600
    ancho = max(ts_max - ts_min, 1) / buckets
    grupos = [{"bytes": 0, "requests": 0} for _ in range(buckets)]
    for x in serie:
        i = min(int((x["timestamp"] - ts_min) / ancho), buckets - 1)
        grupos[i]["bytes"] += x["bytes"]
        grupos[i]["requests"] += x["requests"]
    return [
        {"timestamp": ts_min + ancho * (i + 0.5), "bytes": g["bytes"], "requests": g["requests"]}
        for i, g in enumerate(grupos)
    ]


def get_tendencia_trafico(user: str | None = None, domain: str | None = None, seconds: int | None = None, buckets: int = 20) -> dict:
    """Evolución en el tiempo (bytes y peticiones) de un usuario o dominio
    puntual, para el gráfico de Tendencias.

    Requiere exactamente uno de `user`/`domain` -mismo criterio que
    get_detalle(). En vez de "baldes" de tamaño fijo (ej. "cada hora"), se
    reparte el rango real de timestamps encontrado (del mas viejo al mas
    nuevo) en `buckets` partes iguales: funciona igual de bien con una
    ventana de 7 dias que con "ultimas 1000 peticiones" -que no tiene una
    duracion fija, puede ser 20 minutos o 3 dias segun cuanto trafico haya-,
    sin tener que adivinar el tamaño de balde "correcto" para cada caso.
    """
    from app.services import rollup_service
    if user or domain:
        serie = _con_rollup(rollup_service.serie_entidad, seconds, None, None, user, domain)
        if serie is not None:
            return {"points": _repartir_serie(serie, buckets), "user": user, "domain": domain}
    entries = _read_window(seconds)
    if user:
        entries = [e for e in entries if e["user"] == user]
    if domain:
        entries = [e for e in entries if e["domain"] == domain]

    if not entries:
        return {"points": [], "user": user, "domain": domain}

    ts_min = entries[0]["timestamp"]
    ts_max = entries[-1]["timestamp"]
    span = max(ts_max - ts_min, 1)
    ancho = span / buckets

    grupos = [{"bytes": 0, "requests": 0} for _ in range(buckets)]
    for e in entries:
        idx = min(int((e["timestamp"] - ts_min) / ancho), buckets - 1)
        grupos[idx]["bytes"] += e["bytes"]
        grupos[idx]["requests"] += 1

    puntos = [
        {
            "timestamp": ts_min + ancho * (i + 0.5),
            "bytes": g["bytes"],
            "requests": g["requests"],
        }
        for i, g in enumerate(grupos)
    ]
    return {"points": puntos, "user": user, "domain": domain}


def get_volumen_por_periodo(seconds: int | None = None) -> dict:
    """Volumen de tráfico agrupado en baldes que se adaptan a la ventana
    elegida -antes esto vivía en dos funciones separadas ("por día de la
    semana", que siempre mostraba 7 barras fijas sin importar la ventana, y
    "volumen diario", que agrupaba por día calendario). El problema con la
    primera: elegir "30 días" no cambiaba la FORMA del gráfico, solo sumaba
    más datos a las mismas 7 barras de siempre -confuso, porque el usuario
    esperaba ver 30 barras distintas.

    Ahora la granularidad del balde depende de qué tan larga es la ventana,
    para que el gráfico realmente cambie de forma según lo elegido:
      - ventana <= 1h: baldes de 5 minutos (~12 puntos)
      - ventana <= 24h: baldes de 1 hora (~24 puntos)
      - ventana mayor (7d, 30d) o sin ventana (recientes): un balde por día
        calendario -esto absorbe lo que antes era get_volumen_diario.

    Se devuelve también la granularidad usada, para que el frontend sepa
    cómo formatear las etiquetas del eje X y del tooltip (hora vs fecha).
    """
    from app.services import rollup_service
    r = _con_rollup(rollup_service.volumen_por_periodo, seconds, None, None)
    if r is not None:
        return r
    entries = _read_window(seconds)
    if not entries:
        return {"granularidad": "dia", "puntos": []}

    if seconds is not None and seconds <= 3600:
        granularidad = "minuto"
        ancho = 300
    elif seconds is not None and seconds <= 86400:
        granularidad = "hora"
        ancho = 3600
    else:
        granularidad = "dia"
        ancho = None

    grupos: dict[float, dict] = {}
    for e in entries:
        if granularidad == "dia":
            dt = datetime.fromtimestamp(e["timestamp"], get_tz()).replace(hour=0, minute=0, second=0, microsecond=0)
            clave = dt.timestamp()
        else:
            clave = (int(e["timestamp"]) // ancho) * ancho
        g = grupos.setdefault(clave, {"timestamp": clave, "bytes": 0, "requests": 0})
        g["bytes"] += e["bytes"]
        g["requests"] += 1

    puntos = [grupos[k] for k in sorted(grupos.keys())]
    return {"granularidad": granularidad, "puntos": puntos}


def _get_squid_uptime(db) -> float | None:
    """Uptime de Squid en segundos, desde el Cache Manager (mgr:info).

    Se consulta aqui y no en get_realtime_traffic porque ya hay un servicio
    que parsea este reporte (cache_manager_service), y consultar el Cache
    Manager en cada peticion de 5s seria innecesario -- el uptime cambia
    lentamente. Se devuelve None si Squid no responde: el dashboard muestra
    "sin datos" en ese caso, no un 0 que se leeria como "acaba de arrancar"
    -y Monitoreo Centralizado usa ese mismo None para marcar el nodo como
    "Squid caido" en el arbol (ver TarjetaNodo en PanelCentral.tsx).

    Justamente porque ese None dispara una etiqueta tan fuerte ("Squid
    caido", no "sin datos"), un solo intento fallido no alcanza para
    confiar en el resultado: es una llamada HTTP real a 127.0.0.1, y puede
    fallar por un corte puntual (timeout, Squid recargando su config en
    ese instante) sin que Squid este parado de verdad. Un reintento rapido
    filtra ese ruido; si tambien falla, recien ahi se reporta "caido" -y
    se deja registrado el motivo real en el log (antes se tragaba en
    silencio, sin dejar rastro para diagnosticar por que). Reportado en
    vivo, 2026-09-26: un Squid corriendo se veia "caido" contra un nodo
    con http_port desactualizado en su configuracion.
    """
    from app.services.cache_manager_service import _pedir_reporte, _numero, _PATRONES_INFO

    ultimo_error: Exception | None = None
    for intento in range(2):
        if intento:
            time.sleep(0.3)
        try:
            info_text = _pedir_reporte(db, "info")
            return _numero(info_text, _PATRONES_INFO["uptime_segundos"])
        except Exception as e:
            ultimo_error = e
    logger.warning("No se pudo leer el uptime de Squid via Cache Manager, tras reintentar: %s", ultimo_error)
    return None


def get_dashboard(db=None) -> dict:
    """Dashboard completo: todas las métricas en una sola llamada.

    NO incluye top_users/top_domains/top_blocked/top_blocked_users: son
    rankings acumulativos (Dashboard.tsx los pide aparte con ventana de 24h,
    ver loadData) y no tiene sentido recalcularlos aquí con otra ventana
    distinta -ese resultado se descartaría siempre en el frontend. Antes se
    calculaban igual, tirando a la basura 4 lecturas de log en cada refresco
    (cada 5s con auto-actualizar activado): era trabajo real, solo que nunca
    se usaba.
    """
    from app.services.quota_service import contar_cuotas_en_riesgo
    from app.models.proxy_user import ProxyUser

    return {
        "traffic": get_realtime_traffic(),
        "system": get_system_metrics(),
        "timeline": get_traffic_timeline(),
        "connections": get_recent_connections(10),
        "squid_uptime": _get_squid_uptime(db),
        # Cuenta simple, no la lista de nombres: esto se pinta en el
        # dashboard principal, no es el lugar para señalar personas -el
        # detalle de quién ya está ahí en Gestión > Usuarios.
        "quotas_en_riesgo": contar_cuotas_en_riesgo(db),
        # Solo habilitados: un usuario deshabilitado nunca va a poder
        # aparecer como "conectado ahora", así que contarlo en el total
        # del donut de "Usuarios conectados ahora" haría que el círculo
        # nunca pueda llegar al 100% aunque estén todos los que SÍ pueden
        # navegar en línea a la vez.
        "total_proxy_users": db.query(ProxyUser).filter(ProxyUser.enabled.is_(True)).count() if db else 0,
    }
