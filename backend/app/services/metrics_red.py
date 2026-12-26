"""Contadores de red y del contenedor/servicio de Squid para el dashboard:
buffer del grafico en tiempo real y el "conectado desde" de los usuarios
activos. Separado de metrics_service.py (auditoria CAL-1)."""

import time
import logging
import threading
from datetime import datetime

from app.services.timezone_service import get_tz
from app.services.runtime import get_runtime

logger = logging.getLogger(__name__)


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
