"""Rate limiting simple en memoria para proteger la API (anti fuerza bruta).

La identificación del cliente NO confía en `X-Forwarded-For` a ciegas: esa
cabecera la controla quien hace la petición, así que rotándola se anula
cualquier límite por IP. Solo se acepta cuando la conexión llega desde un
proxy de confianza (el nginx del frontend), que es quien la escribe.
"""

import os
import time
import socket
import logging
from collections import defaultdict, deque

from fastapi import Request
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)

# Ventana de tiempo y máximo de peticiones por IP
WINDOW_SECONDS = 60
# El límite es por IP, no por pestaña ni por sesión: dos pestañas del
# Dashboard abiertas a la vez (cada una sondeando cada 5s, aunque sea el
# mismo admin en el mismo navegador) ya generan ~168 peticiones/min entre
# las dos, por encima de los 120 que había antes -y ahí las 5 llamadas del
# dashboard empezaban a volver 429 en TODAS las pestañas a la vez, aunque no
# hubiera nada raro pasando. Reportado en vivo, 2026-09-24. 400 deja margen
# para varias pestañas simultáneas del mismo admin sin acercarse a lo que
# necesitaría un abuso real (miles/min); el login tiene su propio límite
# mucho más estricto (ver LOGIN_MAX_REQUESTS/LOGIN_MAX_PER_USER) y no cambia.
MAX_REQUESTS_PER_WINDOW = 400

# Rate limit más estricto para el login (anti fuerza bruta)
LOGIN_MAX_REQUESTS = 10  # por IP y minuto
LOGIN_MAX_PER_USER = 5   # por cuenta y minuto (una IP rotada no lo esquiva)

# Purga de entradas inactivas para que el diccionario no crezca sin techo
_PRUNE_EVERY_SECONDS = 300

# Hosts cuyo X-Forwarded-For se acepta. Son los proxies que tenemos delante.
_TRUSTED_PROXY_HOSTS = [
    h.strip()
    for h in os.getenv("TRUSTED_PROXY_HOSTS", "frontend").split(",")
    if h.strip()
]
_TRUSTED_PROXY_TTL = 60

# Estructura de datos: {clave: deque([timestamps])}
_requests = defaultdict(deque)
_last_prune = time.time()

# Cache de IPs de los proxies de confianza: (timestamp, {ip, ...})
_trusted_cache: tuple[float, set[str]] = (0.0, set())


def _trusted_proxy_ips() -> set[str]:
    """Resuelve los hostnames de los proxies de confianza (con caché corta)."""
    global _trusted_cache
    now = time.time()
    cached_at, ips = _trusted_cache
    # Un resultado vacio (nombre que no resuelve) tambien se guarda, con TTL corto: antes se reintentaba en CADA
    # peticion y getaddrinfo bloqueaba el event loop ~1 s por peticion mientras el frontend no resolvia.
    if now - cached_at < (_TRUSTED_PROXY_TTL if ips else 5):
        return ips

    resolved: set[str] = set()
    for host in _TRUSTED_PROXY_HOSTS:
        try:
            for info in socket.getaddrinfo(host, None):
                resolved.add(info[4][0])
        except OSError:
            # El contenedor puede no estar levantado todavía; se reintenta luego.
            continue

    _trusted_cache = (now, resolved)
    return resolved


def _get_client_ip(request: Request) -> str:
    """IP real del cliente.

    Solo se lee `X-Forwarded-For` si la conexión viene de un proxy de confianza;
    en cualquier otro caso se usa la IP del peer, que no se puede falsificar.
    """
    peer = request.client.host if request.client else "unknown"

    if peer in _trusted_proxy_ips():
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            # Cada proxy AÑADE a la derecha la IP de quien le habló; lo que va a la izquierda lo escribe el
            # cliente y se puede falsificar (un XFF distinto por petición esquivaba el límite de intentos).
            # Se toma la primera entrada, de derecha a izquierda, que no sea uno de nuestros proxies.
            confiables = _trusted_proxy_ips()
            partes = [p.strip() for p in forwarded.split(",") if p.strip()]
            for ip in reversed(partes):
                if ip not in confiables:
                    return ip
            if partes:
                return partes[0]

    return peer


def _prune(now: float) -> None:
    """Elimina las claves cuya ventana quedó vacía."""
    global _last_prune
    if now - _last_prune < _PRUNE_EVERY_SECONDS:
        return
    _last_prune = now
    for key in [k for k, w in _requests.items() if not w or now - w[-1] > WINDOW_SECONDS]:
        _requests.pop(key, None)


def _check_rate_limit(key: str, max_requests: int) -> bool:
    """Devuelve True si el cliente excede el límite."""
    now = time.time()
    _prune(now)
    window = _requests[key]

    # Limpiar timestamps antiguos
    while window and now - window[0] > WINDOW_SECONDS:
        window.popleft()

    if len(window) >= max_requests:
        return True

    window.append(now)
    return False


def _too_many(detail: str) -> JSONResponse:
    """Respuesta 429.

    Se devuelve en lugar de lanzar HTTPException: un middleware HTTP corre por
    fuera del ExceptionMiddleware de Starlette, así que una excepción lanzada
    aquí llegaría al cliente como un 500.
    """
    return JSONResponse(
        status_code=429,
        content={"detail": detail},
        headers={"Retry-After": str(WINDOW_SECONDS)},
    )


def _login_key(username: str) -> str:
    return f"login-user:{username.strip().lower()}"


def login_attempts_exceeded(username: str) -> bool:
    """Consulta si la cuenta ya superó el límite de intentos FALLIDOS.

    Es una lectura (no registra nada): a diferencia de `_check_rate_limit`,
    llamar a esto no cuenta como un intento nuevo. Eso es a propósito -ver
    `record_failed_login`- para que una contraseña correcta nunca quede
    bloqueada por los intentos fallidos de otro.
    """
    now = time.time()
    window = _requests[_login_key(username)]
    while window and now - window[0] > WINDOW_SECONDS:
        window.popleft()
    return len(window) >= LOGIN_MAX_PER_USER


def failed_login_count(username: str) -> int:
    """Intentos fallidos contra esta cuenta en la ventana actual (sin registrar nada)."""
    now = time.time()
    window = _requests[_login_key(username)]
    while window and now - window[0] > WINDOW_SECONDS:
        window.popleft()
    return len(window)


def login_failure_delay(count: int) -> float:
    """Espera (segundos) antes de contestar un intento fallido, creciente desde el 3.º de la ventana.

    No bloquea a nadie —una contraseña correcta entra siempre, ver `login_attempts_exceeded`—,
    pero encarece adivinar contraseñas contra una cuenta aunque se reparta entre muchas IP:
    de 6 intentos por minuto en adelante cada respuesta tarda 8 s.
    """
    if count < 3:
        return 0.0
    return float(min(2 ** (count - 3), 8))


def record_failed_login(username: str) -> None:
    """Registra un intento fallido contra esta cuenta.

    Va en la ruta y no en el middleware porque leer el cuerpo de la petición
    desde un middleware consume el stream y la ruta se queda sin formulario.
    Rotar la IP de origen no esquiva este límite: se cuenta por cuenta, no
    por IP.

    A propósito solo se llama cuando la contraseña es INCORRECTA -ver
    `login_attempts_exceeded`-: si esto se llamara para toda petición (sin
    importar si acierta), cualquiera podía tumbar el acceso del admin real
    mandando unas pocas contraseñas mal escritas contra su usuario, sin
    necesidad de acertar nunca ni de moverse de IP -una denegación de
    servicio dirigida y gratis contra una cuenta puntual, distinta de (y más
    barata que) intentar de verdad adivinar la contraseña-.
    """
    # Se anota SIEMPRE (no se usa _check_rate_limit, que deja de contar al llegar al tope): el retraso creciente y el
    # aviso de «5 intentos» necesitan saber cuántos van de verdad, no sólo que se llegó al límite.
    now = time.time()
    _prune(now)
    window = _requests[_login_key(username)]
    while window and now - window[0] > WINDOW_SECONDS:
        window.popleft()
    window.append(now)


async def rate_limit_middleware(request: Request, call_next):
    """Middleware de rate limiting por IP."""
    ip = _get_client_ip(request)
    # request.scope["path"], no request.url.path: la reconstruccion de URL
    # que hace .url.path esta involucrada en varios avisos de starlette
    # (PYSEC-2026-161/248, ver CHANGELOG). scope["path"] es el path ya
    # resuelto por el servidor ASGI, sin pasar por esa reconstruccion -mismo
    # valor en el caso normal, sin la superficie de esos avisos (auditoria
    # 2026-09-09, hallazgo 06-001).
    path = request.scope["path"]

    if path.endswith("/auth/login"):
        if _check_rate_limit(f"login-ip:{ip}", LOGIN_MAX_REQUESTS):
            logger.warning(f"Rate limit de login excedido para IP {ip}")
            return _too_many("Demasiados intentos de login. Espera un minuto.")
    else:
        if _check_rate_limit(f"ip:{ip}", MAX_REQUESTS_PER_WINDOW):
            return _too_many("Demasiadas peticiones. Espera un momento.")

    return await call_next(request)
