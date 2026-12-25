"""Rutas de métricas del proxy en tiempo real.

Todas las funciones de este archivo son `def`, no `async def`, a propósito:
cada una hace trabajo bloqueante de verdad -leer y parsear el access.log
(hasta 400.000 líneas en una ventana de 7 días), o una llamada HTTP síncrona
al Cache Manager de Squid (`cache_manager_service`, hasta 10s de timeout)-
y ninguna hace `await` de nada. Uvicorn corre un solo worker (ver
squidmanager.service) con un único event loop: si estas funciones fueran
`async def`, ese trabajo bloqueante se ejecutaría directamente sobre ese
event loop y congelaría el backend ENTERO -para todos los usuarios, en
cualquier pantalla- mientras dura. Con `def` a secas, Starlette las manda
solas a su threadpool y el event loop queda libre para atender todo lo demás
mientras tanto. El dashboard es el caso que más lo sufre: dispara 5 de estas
llamadas en paralelo cada 5 segundos con auto-actualizar activado, así que
cualquier lentitud puntual (Cache Manager lento, ventana de 7 días grande) se
notaba en todo el panel, no solo en la tarjeta que la pidió.
"""

from fastapi import Request, APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from app.database import get_db
from app.models.admin import Admin
from app.services.auth_service import get_current_admin
from app.services.metrics_service import (
    get_realtime_traffic, get_top_users, get_top_domains,
    get_system_metrics, get_traffic_timeline, get_recent_connections,
    get_dashboard, get_top_blocked_users, get_latencia, get_http_errors,
    get_detalle, VENTANAS_SEGUNDOS, get_totales_actividad, get_tendencia_trafico,
    get_volumen_por_periodo, get_ips_compartidas,
)
from app.services.pdf_report_service import generar_pdf_actividad
from app.services.anomaly_service import get_anomalias_recientes
from app.services.quota_service import cuotas_excedidas
from app.utils import utcnow

# Traduce la ventana elegida en el filtro global ("1h"/"24h"/"7d") a segundos.
# Cualquier otro valor (incluido None/ausente) preserva el comportamiento
# historico: ultimas 1000 peticiones, sin filtrar por fecha.
def _ventana_a_segundos(ventana: str | None) -> int | None:
    return VENTANAS_SEGUNDOS.get(ventana) if ventana else None

router = APIRouter()


@router.get("/traffic")
def traffic(_: Admin = Depends(get_current_admin)):
    """Tráfico REAL en tiempo real desde Docker network stats."""
    return get_realtime_traffic()


_DESDE_DESC = "Timestamp unix de inicio de un rango libre. Junto con hasta, reemplaza a ventana."
_HASTA_DESC = "Timestamp unix de fin de un rango libre. Junto con desde, reemplaza a ventana."


@router.get("/top-users")
def top_users(
    limit: int = Query(10, ge=1, le=50),
    ventana: str | None = Query(None, description="1h, 24h, 7d — vacío = últimas 1000 peticiones"),
    sort_by: str = Query("bytes", pattern="^(bytes|requests)$"),
    desde: float | None = Query(None, description=_DESDE_DESC),
    hasta: float | None = Query(None, description=_HASTA_DESC),
    _: Admin = Depends(get_current_admin),
):
    """Top usuarios por bytes transferidos o por cantidad de peticiones (desde access.log)."""
    return get_top_users(limit, seconds=_ventana_a_segundos(ventana), sort_by=sort_by, desde=desde, hasta=hasta)


@router.get("/top-domains")
def top_domains(
    limit: int = Query(10, ge=1, le=50),
    denied: bool = Query(False),
    ventana: str | None = Query(None, description="1h, 24h, 7d — vacío = últimas 1000 peticiones"),
    sort_by: str = Query("requests", pattern="^(bytes|requests)$"),
    desde: float | None = Query(None, description=_DESDE_DESC),
    hasta: float | None = Query(None, description=_HASTA_DESC),
    _: Admin = Depends(get_current_admin),
):
    """Top dominios visitados o bloqueados (desde access.log)."""
    return get_top_domains(
        limit, denied_only=denied, seconds=_ventana_a_segundos(ventana), sort_by=sort_by,
        desde=desde, hasta=hasta,
    )


@router.get("/top-blocked-users")
def top_blocked_users(
    limit: int = Query(10, ge=1, le=50),
    ventana: str | None = Query(None, description="1h, 24h, 7d — vacío = últimas 1000 peticiones"),
    desde: float | None = Query(None, description=_DESDE_DESC),
    hasta: float | None = Query(None, description=_HASTA_DESC),
    db: Session = Depends(get_db),
    _: Admin = Depends(get_current_admin),
):
    """Usuarios con más peticiones denegadas (desde access.log), cruzado
    contra si la cuenta está realmente deshabilitada o no."""
    return get_top_blocked_users(limit, db=db, seconds=_ventana_a_segundos(ventana), desde=desde, hasta=hasta)


@router.get("/ips-compartidas")
def ips_compartidas(
    limit: int = Query(10, ge=1, le=50),
    ventana: str | None = Query(None, description="1h, 24h, 7d — vacío = últimas 1000 peticiones"),
    desde: float | None = Query(None, description=_DESDE_DESC),
    hasta: float | None = Query(None, description=_HASTA_DESC),
    _: Admin = Depends(get_current_admin),
):
    """IPs con más de un usuario autenticado distinto (desde access.log)."""
    return get_ips_compartidas(limit, seconds=_ventana_a_segundos(ventana), desde=desde, hasta=hasta)


@router.get("/totales-actividad")
def totales_actividad(
    ventana: str | None = Query(None, description="1h, 24h, 7d — vacío = últimas 1000 peticiones"),
    desde: float | None = Query(None, description=_DESDE_DESC),
    hasta: float | None = Query(None, description=_HASTA_DESC),
    _: Admin = Depends(get_current_admin),
):
    """Totales reales (todos los usuarios/dominios, no solo el top N) para
    el % de concentración y el "Total" de Actividad de red."""
    return get_totales_actividad(seconds=_ventana_a_segundos(ventana), desde=desde, hasta=hasta)


@router.get("/actividad/export-pdf")
def actividad_export_pdf(
    request: Request,
    ventana: str | None = Query(None, description="1h, 24h, 7d, 30d — vacío = últimas 1000 peticiones"),
    desde: float | None = Query(None, description=_DESDE_DESC),
    hasta: float | None = Query(None, description=_HASTA_DESC),
    db: Session = Depends(get_db),
    _: Admin = Depends(get_current_admin),
):
    """Informe en PDF de Actividad de red: todas las pestañas, con sus gráficas,
    el periodo elegido (ventana o rango libre) y en el idioma del panel."""
    from app.i18n import idioma_de_cabecera
    idioma = idioma_de_cabecera(request.headers.get("accept-language"))
    pdf_bytes = generar_pdf_actividad(ventana, db=db, idioma=idioma, desde=desde, hasta=hasta)
    stamp = utcnow().strftime("%Y%m%d-%H%M%S")
    return StreamingResponse(
        iter([pdf_bytes]),
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename=actividad-red-{stamp}.pdf"},
    )


@router.get("/cuotas-excedidas")
def cuotas_excedidas_route(
    db: Session = Depends(get_db),
    _: Admin = Depends(get_current_admin),
):
    """Cuotas de navegación (por usuario o por grupo) que ya llegaron o
    pasaron su límite -pestaña "Cuota excedida" de Actividad de red."""
    return cuotas_excedidas(db)


@router.get("/detalle")
def detalle(
    user: str | None = Query(None),
    domain: str | None = Query(None),
    ventana: str | None = Query(None, description="1h, 24h, 7d — vacío = últimas 1000 peticiones"),
    limit: int = Query(50, ge=1, le=200),
    denied: bool = Query(False, description="Solo peticiones bloqueadas -drill-down desde un ranking de bloqueos"),
    errors: bool = Query(False, description="Solo errores HTTP reales (4xx/5xx sin contar 401/403/407) -drill-down desde Errores HTTP"),
    _: Admin = Depends(get_current_admin),
):
    """Detalle de peticiones de un usuario o dominio puntual (drill-down
    desde un ranking de Actividad de red)."""
    if not user and not domain:
        return []
    return get_detalle(
        user=user, domain=domain, seconds=_ventana_a_segundos(ventana),
        limit=limit, denied_only=denied, errors_only=errors,
    )


@router.get("/tendencia-trafico")
def tendencia_trafico(
    user: str | None = Query(None),
    domain: str | None = Query(None),
    ventana: str | None = Query(None, description="1h, 24h, 7d — vacío = últimas 1000 peticiones"),
    buckets: int = Query(20, ge=2, le=100),
    _: Admin = Depends(get_current_admin),
):
    """Evolución en el tiempo (bytes/peticiones) de un usuario o dominio
    puntual, para el gráfico de Tendencias."""
    if not user and not domain:
        return {"points": [], "user": None, "domain": None}
    return get_tendencia_trafico(user=user, domain=domain, seconds=_ventana_a_segundos(ventana), buckets=buckets)


@router.get("/volumen-por-periodo")
def volumen_por_periodo(
    ventana: str | None = Query(None, description="1h, 24h, 7d, 30d — vacío = últimas 1000 peticiones"),
    _: Admin = Depends(get_current_admin),
):
    """Volumen de tráfico en baldes que se adaptan a la ventana elegida
    (minutos/horas/días), para Panorama."""
    return get_volumen_por_periodo(seconds=_ventana_a_segundos(ventana))


@router.get("/actividad-serie")
def actividad_serie(
    tipo: str = Query(..., pattern="^(usuarios|dominios|bloqueados-dominio|bloqueados-usuario|ips-compartidas)$"),
    ventana: str | None = Query(None, description="24h, 7d, 30d"),
    desde: float | None = Query(None, description=_DESDE_DESC),
    hasta: float | None = Query(None, description=_HASTA_DESC),
    _: Admin = Depends(get_current_admin),
):
    """Evolución en el tiempo propia de cada pestaña de Actividad de red."""
    from app.services import rollup_service
    seconds = _ventana_a_segundos(ventana)
    if not rollup_service.disponible(seconds, desde, hasta):
        return {"granularidad": "hora", "puntos": []}
    return rollup_service.actividad_serie(tipo, seconds, desde, hasta)


@router.get("/rendimiento-serie")
def rendimiento_serie(
    ventana: str | None = Query(None, description="24h, 7d, 30d"),
    desde: float | None = Query(None, description=_DESDE_DESC),
    hasta: float | None = Query(None, description=_HASTA_DESC),
    _: Admin = Depends(get_current_admin),
):
    """Latencia media y errores a lo largo del tiempo (Latencia y errores)."""
    from app.services import rollup_service
    seconds = _ventana_a_segundos(ventana)
    if not rollup_service.disponible(seconds, desde, hasta):
        return {"granularidad": "hora", "puntos": []}
    return rollup_service.rendimiento_serie(seconds, desde, hasta)


@router.get("/latencia")
def latencia(
    limit: int = Query(10, ge=1, le=50),
    ventana: str | None = Query(None, description="1h, 24h, 7d — vacío = últimas 1000 peticiones"),
    _: Admin = Depends(get_current_admin),
):
    """Latencia general (media/p50/p95) y dominios más lentos (desde access.log)."""
    return get_latencia(limit, seconds=_ventana_a_segundos(ventana))


@router.get("/errores-http")
def errores_http(
    limit: int = Query(10, ge=1, le=50),
    ventana: str | None = Query(None, description="1h, 24h, 7d — vacío = últimas 1000 peticiones"),
    _: Admin = Depends(get_current_admin),
):
    """Códigos de error HTTP más frecuentes y qué dominios los generan (desde access.log)."""
    return get_http_errors(limit, seconds=_ventana_a_segundos(ventana))


@router.get("/system")
def system(_: Admin = Depends(get_current_admin)):
    """Métricas del sistema (CPU, RAM, disco) desde Docker stats."""
    return get_system_metrics()


@router.get("/timeline")
def timeline(_: Admin = Depends(get_current_admin)):
    """Timeline de tráfico REAL desde buffer de Docker network stats."""
    return get_traffic_timeline()


@router.get("/connections")
def connections(
    limit: int = Query(20, ge=1, le=100),
    _: Admin = Depends(get_current_admin),
):
    """Últimas conexiones registradas (desde access.log)."""
    return get_recent_connections(limit)


@router.get("/dashboard")
def dashboard_all(db: Session = Depends(get_db), _: Admin = Depends(get_current_admin)):
    """Dashboard completo: todas las métricas en una sola llamada."""
    return get_dashboard(db=db)


@router.get("/usuarios-conectados")
def usuarios_conectados_route(_: Admin = Depends(get_current_admin)):
    """Solo los nombres de usuario conectados ahora mismo (últimos 60s de
    access.log).

    A propósito NO reusa /dashboard: ese endpoint además calcula CPU/RAM,
    el timeline de tráfico, las últimas conexiones y las cuotas en riesgo
    -trabajo real de sobra para algo que en Usuarios (ProxyUsers.tsx) solo
    necesita esta lista, para el filtro "Solo conectados ahora". Pedirle
    el dashboard completo desde ahí duplicaba ese trabajo cada 8s (encima
    del propio sondeo de 5s del Dashboard si estaba abierto a la vez) y
    bajo carga real eso alcanzaba a saturar el pool de conexiones -
    reportado en vivo, 2026-09-28: 10+ segundos para cargar Usuarios y la
    lista de conectados llegaba vacía porque la llamada al dashboard
    completo directamente fallaba por lenta.
    """
    return get_realtime_traffic()["active_users"]


@router.get("/panorama")
def panorama_route(
    ventana: str = Query("24h", pattern="^(24h|7d|30d)$"),
    db: Session = Depends(get_db),
    _: Admin = Depends(get_current_admin),
):
    """Panorama del servicio en 24h, 7d o 30d: indicadores con su comparación
    contra el periodo anterior, series, reparto de respuestas, rankings,
    quién crece o decrece y mapa de calor. Sale de los agregados por hora
    (rollup_service), no del access.log: responde en milisegundos. Suma el
    estado actual de cuotas y las anomalías recientes."""
    from app.services import rollup_service
    from app.services.quota_service import contar_cuotas_en_riesgo

    segundos = {"24h": 86400, "7d": 7 * 86400, "30d": 30 * 86400}[ventana]
    if not rollup_service.disponible(segundos):
        return {"disponible": False}
    datos = rollup_service.panorama(segundos)
    datos["disponible"] = True
    datos["cuotas"] = {"en_riesgo": contar_cuotas_en_riesgo(db), "excedidas": cuotas_excedidas(db)}
    datos["anomalias"] = get_anomalias_recientes(horas=segundos / 3600 if segundos <= 7 * 86400 else 168, limit=8)
    return datos


@router.get("/anomalias-recientes")
def anomalias_recientes(
    horas: float = Query(24, ge=1, le=168),
    limit: int = Query(10, ge=1, le=50),
    _: Admin = Depends(get_current_admin),
):
    """Anomalías detectadas por reglas simples (ver anomaly_service.py) en las
    últimas `horas` -para el aviso del dashboard, aparte de lo que ya se haya
    mandado por email/Telegram si esos canales están configurados."""
    return get_anomalias_recientes(horas=horas, limit=limit)
