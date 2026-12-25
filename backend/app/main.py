"""App principal FastAPI - SquidManager Backend."""
# build-lineage: 6b800719-eeeb-43f8-8e6e-92ffbbbb4455

import logging
import secrets
import string
import os
import subprocess
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from sqlalchemy import inspect, text
from sqlalchemy.exc import OperationalError

from fastapi import Request
from fastapi.exception_handlers import http_exception_handler
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.config import settings
from app.i18n import idioma_de_cabecera, traducir_dinamico
from app.database import engine, SessionLocal
from app.models import *  # noqa: F403 - importa todos los modelos
from app.routes import usuarios_busqueda
from app.routes import modules as modules_routes
from app.routes import system_time as system_time_routes
from app.routes import auth, proxy_users, acls, access_rules, squid_config, ldap, delay_pools, audit, metrics, admins, backup, logs, notifications, user_groups, syslog, parent_proxy, kerberos, ai, update, cache_manager, contact, smtp, quotas, group_quotas, network, central, search, self_service
from app.middleware import rate_limit_middleware

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parent.parent


def _commit_actual() -> str:
    """Hash corto del commit desplegado, para identificar una instancia real.

    APP_VERSION identifica una versión publicada, no un despliegue concreto:
    dos servidores en la misma versión pueden llevar commits distintos si uno
    quedó a mitad de actualizar. En instalación nativa el repo clonado sí
    tiene `.git`; en Docker el contexto de build es solo `backend/` (sin
    `.git`), así que ahí no hay forma de saberlo desde dentro del contenedor
    y se informa como "desconocido" en vez de fallar o mentir.
    """
    try:
        resultado = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            # En Docker el código está en /app, sin .git: el repo es el proyecto montado en PROJECT_DIR.
            cwd=(os.environ.get("PROJECT_DIR") if os.environ.get("PROJECT_DIR") and os.path.isdir(os.environ.get("PROJECT_DIR", "")) and os.environ.get("DEPLOY_MODE", "").strip().lower() != "native" else BACKEND_DIR.parent),
            capture_output=True, text=True, timeout=3,
        )
        if resultado.returncode == 0:
            return resultado.stdout.strip()
    except Exception as e:
        logger.debug("No se pudo leer el commit desplegado: %s", e)
    return "desconocido"


COMMIT_ACTUAL = _commit_actual()
_commit_cache = {"t": 0.0, "v": COMMIT_ACTUAL}


def commit_vigente() -> str:
    """Commit del checkout AHORA (con caché de 30 s). Una actualización que solo cambia archivos
    que no obligan a recrear el contenedor (p. ej. documentación) deja el proceso corriendo: el
    valor calculado al arrancar quedaba desfasado respecto al código desplegado."""
    import time
    if time.time() - _commit_cache["t"] > 30:
        _commit_cache.update(t=time.time(), v=_commit_actual())
    return _commit_cache["v"]


def _explicar_fallo_de_conexion(error: Exception) -> None:
    """Traduce un fallo de conexión con la base a algo accionable.

    Sin esto, el arranque muere con un volcado de más de cien líneas de
    SQLAlchemy donde la causa real aparece enterrada en la penúltima. La más
    habitual, además, no se adivina leyendo el error: el volumen de datos de
    PostgreSQL viene de una instalación anterior y conserva su contraseña,
    porque POSTGRES_PASSWORD solo se aplica al crear la base por primera vez.
    """
    detalle = str(error)

    if "password authentication failed" in detalle:
        logger.error(
            "\n"
            "  No se pudo entrar en la base de datos: contraseña rechazada.\n"
            "\n"
            "  Lo más probable es que el volumen de PostgreSQL venga de una\n"
            "  instalación anterior. La contraseña de una base ya creada no se\n"
            "  cambia poniendo otra en el .env: POSTGRES_PASSWORD solo surte\n"
            "  efecto la primera vez, cuando la base se crea vacía.\n"
            "\n"
            "  Dos salidas:\n"
            "\n"
            "  1) Empezar de cero. BORRA TODOS LOS DATOS (usuarios del proxy,\n"
            "     reglas, historial):\n"
            "         docker compose down -v && docker compose up -d\n"
            "\n"
            "  2) Conservar los datos: recupera la DB_PASS con la que se creó\n"
            "     la base y ponla en el .env, luego:\n"
            "         docker compose up -d\n"
        )
    elif "could not translate host name" in detalle or "Connection refused" in detalle:
        logger.error(
            "\n"
            "  No se pudo contactar con la base de datos.\n"
            "\n"
            "  Comprueba que el contenedor está en marcha y sano:\n"
            "      docker compose ps db\n"
            "      docker compose logs db\n"
        )
    else:
        logger.error(f"No se pudo conectar a la base de datos: {detalle}")


def run_migrations():
    """Pone el esquema al día con Alembic.

    Si la base ya tiene tablas pero no historial de Alembic (instalaciones
    anteriores, creadas con create_all), se marca la revisión baseline y a
    partir de ahí se aplican las migraciones nuevas con normalidad.
    """
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))

    try:
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
    except OperationalError as e:
        _explicar_fallo_de_conexion(e)
        raise

    if "alembic_version" not in tables and "admins" in tables:
        logger.info("Base de datos preexistente sin historial de Alembic: marcando baseline 0001")
        command.stamp(cfg, "0001")

    command.upgrade(cfg, "head")

    # Alembic reconfigura el logging al migrar y deja el nivel raíz en el que
    # declara su alembic.ini (WARN), por debajo del que usa la aplicación. Sin
    # devolverlo a su sitio, todo lo que el backend registre con logger.info()
    # a partir de aquí se descarta en silencio: el arranque parecía cortarse a
    # mitad y en producción se perdían los avisos informativos.
    logging.getLogger().setLevel(logging.INFO)

    logger.info("Migraciones aplicadas")


ADMIN_INICIAL = "admin-inicial.txt"


def guardar_contrasena_inicial(password: str):
    from app.utils import estado
    p = estado.ruta(ADMIN_INICIAL)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(password + "\n")
    return p


def borrar_contrasena_inicial() -> None:
    from app.utils import estado
    estado.ruta(ADMIN_INICIAL).unlink(missing_ok=True)


def exigir_data_key() -> None:
    """Sin DATA_KEY las credenciales de terceros se guardaban en claro y sin aviso (auditoría 2026-12-24, SEC-2).
    En producción no se arranca; con DEBUG solo se avisa. Los instaladores y upgrade-docker.sh la generan."""
    if settings.DATA_KEY:
        return
    if settings.DEBUG:
        logger.warning("DATA_KEY vacía: las credenciales de terceros se guardan sin cifrar (válido solo en desarrollo).")
        return
    raise SystemExit("DATA_KEY no está definida en el .env: sin ella las credenciales se guardarían en claro. "
                     "Genérala con «openssl rand -hex 32» (y guárdala junto a las copias de la base) o vuelve a "
                     "ejecutar el instalador.")


def seed_data():
    """Crea el administrador inicial y la configuración por defecto de Squid."""
    from app.models.admin import Admin
    from app.models.squid_settings import SquidSetting
    from app.services.auth_service import get_password_hash

    db = SessionLocal()
    try:
        admin = db.query(Admin).filter(Admin.username == "admin").first()
        if not admin:
            # Sin contraseña fija en el código: o la define el operador por
            # entorno, o se genera aleatoria y se muestra una única vez.
            password = settings.ADMIN_INITIAL_PASSWORD
            generated = False
            if not password:
                alphabet = string.ascii_letters + string.digits
                password = "".join(secrets.choice(alphabet) for _ in range(16))
                generated = True

            admin = Admin(
                username="admin",
                password_hash=get_password_hash(password),
                email="admin@local",
                role="superadmin",
                must_change_password=True,
            )
            db.add(admin)
            if generated:
                # Ni en el log (lo lee cualquiera del grupo docker) ni en el .env: en un archivo 600 del estado, que
                # lee el instalador y se borra al cambiarla (auditoría 2026-12-24, SEC-3).
                archivo = guardar_contrasena_inicial(password)
                logger.warning(
                    "Administrador inicial creado (usuario admin). Contraseña inicial en: %s "
                    "(se borra al cambiarla; se pedirá en el primer inicio de sesión).", archivo,
                )
            else:
                logger.info("Administrador inicial creado con ADMIN_INITIAL_PASSWORD")

        defaults = {
            "http_port": ("3128", "network", "Puerto de escucha del proxy"),
            "cache_mem": ("128 MB", "cache", "Memoria RAM para caché"),
            "cache_dir": ("ufs /var/spool/squid 100 16 256", "cache", "Directorio de caché en disco"),
            "maximum_object_size": ("4 MB", "cache", "Tamaño máximo de objeto cacheable"),
            "auth_children": ("5", "security", "Procesos helper de autenticación"),
            "auth_realm": ("SquidManager Proxy", "security", "Realm de autenticación"),
            "credentialsttl": ("2 hours", "security", "TTL de credenciales"),
            # 'basic' o 'digest'. Excluyentes entre sí -Negotiate (Kerberos)
            # sigue coexistiendo con cualquiera de los dos-. Digest solo
            # autentica usuarios locales del proxy, no LDAP.
            "proxy_auth_scheme": (
                "basic", "security",
                "Esquema de autenticación del proxy: basic, digest o none "
                "(sin autenticación local, solo para un hijo con proxy padre)",
            ),
            "access_log": ("/var/log/squid/access.log", "logging", "Ruta del log de acceso"),
            "cache_log": ("/var/log/squid/cache.log", "logging", "Ruta del log de caché"),
            # Con un sufijo único por instalación, no por capricho: Squid
            # rechaza como bucle de reenvío cualquier petición cuya cabecera
            # Via ya lleve su propio nombre. Dos SquidManager encadenados con
            # el mismo nombre se cortan entre sí, y el error que devuelven
            # ("403 Acceso Denegado") no menciona el motivo.
            "visible_hostname": (
                f"squidmanager-{secrets.token_hex(3)}", "general",
                "Nombre con el que el proxy se identifica. Debe ser distinto "
                "en cada proxy de una cadena: Squid corta como bucle lo que "
                "ya lleve su nombre en la cabecera Via.",
            ),
            "refresh_pattern": (". 0 20% 4320", "cache", "Patrón de refresco"),
            "error_language": ("es", "general", "Idioma de las páginas de error"),
            "ssl_bump_exclude": (
                "", "security",
                "Dominios que NO se descifran (uno por línea o separados por espacios)",
            ),
            # Pensado para destinos que no manejan autenticación de proxy
            # (Windows Update, telemetría de Office, un SaaS sin proxy-auth):
            # a diferencia de trusted_sources (por IP de origen), esto exime
            # por el DOMINIO DE DESTINO, sin importar quién lo pida.
            "auth_exempt_domains": (
                "", "security",
                "Dominios que no requieren autenticación, sin importar el origen "
                "(uno por línea o separados por espacios)",
            ),
        }
        for key, (value, category, description) in defaults.items():
            if not db.query(SquidSetting).filter(SquidSetting.key == key).first():
                db.add(SquidSetting(key=key, value=value, category=category, description=description))
        logger.info("Configuración inicial de Squid cargada")

        db.commit()
    finally:
        db.close()


def _es_configuracion_provisional(ruta: Path) -> bool:
    """¿Todavía no está aplicada la configuración definitiva de Squid?

    Antes se reconocía la provisional por su propio marcador («Configuración
    inicial temporal», que escriben tanto el entrypoint de Docker como el
    instalador nativo). El problema real, encontrado probando un upgrade en
    vivo (una VM de pruebas, 2026-09-08): en Docker, el volumen compartido de
    /etc/squid puede llegar vacío y Docker lo autopobla con el squid.conf de
    fábrica que trae la propia imagen de Squid -de compilarlo/instalarlo-,
    ANTES de que el entrypoint de Squid alcance a pisarlo con el
    provisional. Si el backend hace esta comprobación justo en esa ventana,
    el archivo existe pero no contiene «inicial temporal» -tampoco es la
    definitiva-, así que el chequeo viejo concluía "ya está aplicada" y
    nunca programaba los reintentos: el proxy quedaba con el `squid.conf` de
    fábrica -sin las ACL del provisional siquiera-, indefinidamente, sin
    ningún aviso.

    Se invierte el criterio para no depender de reconocer TODOS los
    contenidos que no son la definitiva: alcanza con reconocer la propia
    definitiva (el marcador que escribe apply_squid_config, ver
    templates/squid.conf.j2) y tratar cualquier otra cosa -provisional,
    de fábrica, vacío, lo que sea- como pendiente de generar.
    """
    if not ruta.exists():
        return True
    try:
        contenido = ruta.read_text(errors="replace")
    except OSError as e:
        logger.warning(f"No se pudo leer {ruta}: {e}")
        return False
    return "SquidManager - Configuración generada automáticamente" not in contenido


def _aplicar_configuracion_definitiva():
    """Escribe la configuración real de Squid si aún rige la provisional.

    El arranque provisional niega todo salvo localhost a propósito, para no
    dejar un proxy abierto a la LAN mientras nadie ha entrado al panel. El
    precio es que el proxy no sirve a nadie hasta que se aplica la definitiva,
    y hasta ahora eso había que hacerlo a mano sin que nada lo dijera.

    Se reintenta en segundo plano porque en modo Docker el contenedor de Squid
    puede tardar mucho en estar listo la primera vez (compila desde fuente), y
    la validación de la configuración se ejecuta dentro de él.
    """
    import threading
    import time

    ruta = Path(settings.SQUID_CONFIG_PATH)
    if not _es_configuracion_provisional(ruta):
        # El fichero en disco YA es la definitiva. Normalmente eso significa
        # que Squid la está sirviendo y no hay nada que hacer. Pero puede que
        # una corrida anterior la escribiera y no llegara a recargar Squid
        # -el caso real: el fallo de project_dir() bajo /root (corregido en
        # 0.24.6) tumbaba apply_squid_config DESPUÉS de escribir el fichero
        # pero ANTES del `squid -k reconfigure`, y al arrancar de nuevo esta
        # comprobación veía el marcador y no reintentaba nada: Squid seguía
        # con la provisional en memoria (solo localhost) indefinidamente-.
        # Un reconfigure es idempotente y barato: garantiza que el proceso
        # corre lo que hay en disco. Si Squid no está listo, no pasa nada.
        def reconciliar():
            import time as _t

            from app.services.squid_service import reload_squid

            for _ in range(10):
                try:
                    ok, _msg = reload_squid()
                    if ok:
                        return
                except Exception as e:  # noqa: BLE001 - nunca debe tumbar el arranque
                    logger.warning("La recarga de Squid al arrancar falló; se reintenta: %s", e)
                _t.sleep(30)

        threading.Thread(target=reconciliar, name="reconfig-reconcilia", daemon=True).start()
        return

    def tarea():
        from app.services.squid_service import apply_squid_config

        for intento in range(1, 41):  # ~20 min de margen
            try:
                db = SessionLocal()
                try:
                    resultado = apply_squid_config(db)
                finally:
                    db.close()
                if resultado.get("status") == "ok":
                    logger.info(
                        "Configuración definitiva de Squid aplicada automáticamente "
                        f"en el arranque (intento {intento}). El proxy ya exige "
                        "autenticación."
                    )
                    return
                motivo = resultado.get("message", "sin detalle")
            except Exception as e:  # noqa: BLE001 - nunca debe tumbar el arranque
                motivo = str(e)
            if intento == 1:
                logger.info(f"Squid aún no está listo para aplicar la configuración: {motivo}")
            time.sleep(30)

        logger.warning(
            "No se pudo aplicar la configuración definitiva de Squid. El proxy "
            "sigue con el arranque provisional, que solo permite localhost: "
            "entra al panel y pulsa «Aplicar cambios»."
        )

    threading.Thread(target=tarea, name="config-inicial", daemon=True).start()


def _avisar_si_hay_varios_procesos() -> None:
    """Las tareas periódicas, los límites de intentos y las importaciones en segundo plano viven en la memoria de UN proceso:
    con varios se duplicarían las tareas y se multiplicarían los límites (auditoría 02-N01)."""
    import os
    try:
        procesos = int(os.getenv("WEB_CONCURRENCY", "1") or "1")
    except ValueError:
        return
    if procesos > 1:
        logger.warning(
            "WEB_CONCURRENCY=%d: SquidManager está pensado para UN solo proceso del backend. Con varios, las tareas "
            "periódicas se duplican y los límites de intentos de acceso se multiplican. Deja WEB_CONCURRENCY=1.", procesos)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Iniciando SquidManager Backend...")
    _avisar_si_hay_varios_procesos()
    exigir_data_key()
    run_migrations()
    seed_data()
    logger.info("Base de datos inicializada")

    _aplicar_configuracion_definitiva()

    from app.services.syslog_service import start_syslog_forwarder
    start_syslog_forwarder()

    from app.services.update_service import start_update_checker
    start_update_checker()

    from app.services.category_sync_service import start_category_sync
    start_category_sync()

    from app.services.quota_service import start_quota_tracker
    start_quota_tracker()

    from app.services.anomaly_service import start_anomaly_detector
    start_anomaly_detector()

    from app.services.node_alert_service import start_node_alert_monitor
    start_node_alert_monitor()

    from app.services.rollup_service import start_rollup_service
    start_rollup_service()
    from app.services.daily_report_service import start_daily_report
    start_daily_report()

    from app.services.ai_service import start_doc_indexer
    start_doc_indexer()

    _hilos_esperados.update(t.name for t in threading.enumerate() if t.name in HILOS_DE_FONDO)

    yield
    logger.info("Deteniendo SquidManager Backend...")


# La documentación interactiva queda expuesta solo en modo depuración: sin
# autenticación delante, es un mapa completo de la API para cualquiera.
app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    lifespan=lifespan,
    docs_url="/docs" if settings.DEBUG else None,
    redoc_url="/redoc" if settings.DEBUG else None,
    openapi_url="/openapi.json" if settings.DEBUG else None,
)

# CORS: lista explícita de orígenes. Con "*" y allow_credentials=True Starlette
# refleja el origen de quien pregunte, que equivale a no tener CORS.
if settings.cors_origin_list:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

# Traduccion de los mensajes de error.
#
# Se hace en un solo sitio, y no en los 60 puntos donde se lanzan, porque la
# clave de cada mensaje es el propio texto en espanol: no hay que tocar ninguna
# ruta, y un mensaje que todavia no este traducido sale en espanol en lugar de
# como un codigo interno. Sin esto, traducir solo el panel deja una aplicacion
# que esta en ingles hasta que algo falla y entonces contesta en espanol.
@app.exception_handler(StarletteHTTPException)
async def traducir_errores(request: Request, exc: StarletteHTTPException):
    if isinstance(exc.detail, str):
        idioma = idioma_de_cabecera(request.headers.get("accept-language"))
        exc = StarletteHTTPException(
            status_code=exc.status_code,
            detail=traducir_dinamico(exc.detail, idioma),
            headers=getattr(exc, "headers", None),
        )
    return await http_exception_handler(request, exc)


# Rate limiting (anti fuerza bruta)
app.middleware("http")(rate_limit_middleware)

# Registrar rutas
app.include_router(auth.router, prefix="/api/auth", tags=["Autenticación"])
app.include_router(proxy_users.router, prefix="/api/proxy-users", tags=["Usuarios del Proxy"])
app.include_router(self_service.router, prefix="/api/self", tags=["Autoservicio de usuarios"])
app.include_router(usuarios_busqueda.router, prefix="/api/users", tags=["Búsqueda de usuarios"])
app.include_router(acls.router, prefix="/api/acls", tags=["ACLs"])
app.include_router(access_rules.router, prefix="/api/access-rules", tags=["Reglas de Acceso"])
app.include_router(squid_config.router, prefix="/api/squid", tags=["Configuración Squid"])
app.include_router(ldap.router, prefix="/api/ldap", tags=["LDAP"])
app.include_router(delay_pools.router, prefix="/api/delay-pools", tags=["Delay Pools"])
app.include_router(modules_routes.router, prefix="/api/modules", tags=["Módulos"])
app.include_router(system_time_routes.router, prefix="/api/system/timezone", tags=["Zona horaria"])
app.include_router(audit.router, prefix="/api/audit", tags=["Auditoría"])
app.include_router(metrics.router, prefix="/api/metrics", tags=["Métricas"])

# Las métricas se sirven además bajo /api/panel, y el panel web usa ESA ruta.
#
# No es un capricho: los bloqueadores de anuncios y los filtros de privacidad
# (uBlock, AdGuard, los escudos de Brave) cortan por defecto cualquier URL que
# contenga «metrics», porque la asocian a telemetría. La petición ni siquiera
# sale del navegador, así que en el servidor no queda ni rastro: el dashboard
# se quedaba cargando para siempre y no había nada que mirar.
#
# Justo la gente que administra un proxy es la que suele llevar bloqueador, así
# que esto no era un caso raro. Se conserva /api/metrics para quien ya consuma
# la API desde fuera.
app.include_router(metrics.router, prefix="/api/panel", tags=["Métricas"])
app.include_router(admins.router, prefix="/api/admins", tags=["Administradores"])
app.include_router(backup.router, prefix="/api/backup", tags=["Backup/Restore/Import"])
app.include_router(logs.router, prefix="/api/logs", tags=["Logs"])
app.include_router(notifications.router, prefix="/api/notifications", tags=["Notificaciones"])
app.include_router(user_groups.router, prefix="/api/groups", tags=["Grupos de usuarios"])
app.include_router(syslog.router, prefix="/api/syslog", tags=["Syslog externo"])
app.include_router(parent_proxy.router, prefix="/api/parent-proxy", tags=["Proxy padre"])
app.include_router(kerberos.router, prefix="/api/kerberos", tags=["Kerberos"])
app.include_router(ai.router, prefix="/api/ai", tags=["Asistente de IA"])
app.include_router(update.router, prefix="/api/update", tags=["Actualizaciones"])
app.include_router(cache_manager.router, prefix="/api/cache-manager", tags=["Estadísticas de caché"])
app.include_router(contact.router, prefix="/api/contact", tags=["Contacto"])
app.include_router(smtp.router, prefix="/api/smtp", tags=["SMTP"])
app.include_router(quotas.router, prefix="/api/quotas", tags=["Cuotas de navegación"])
app.include_router(group_quotas.router, prefix="/api/group-quotas", tags=["Cuotas de navegación por grupo"])
app.include_router(search.router, prefix="/api/search", tags=["Búsqueda global"])
app.include_router(network.router, prefix="/api/network", tags=["Red"])
app.include_router(central.router, prefix="/api/central", tags=["Monitoreo centralizado"])


@app.get("/")
async def root():
    return {
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
    }


# Hilos de fondo de larga vida (auditoría 2026-12-24, OBS-1). Se esperan los que seguían vivos al terminar el arranque:
# alguno no arranca según la configuración, y el indexador de la IA termina solo.
HILOS_DE_FONDO = ("quota-tracker", "rollup-service", "anomaly-detector", "syslog-forwarder", "update-checker",
                  "category-sync", "node-alert-monitor", "daily-report")
_hilos_esperados: set[str] = set()


def _comprobar_bd() -> str | None:
    try:
        with engine.connect() as c:
            c.execute(text("SELECT 1"))
        return None
    except Exception as e:  # noqa: BLE001 - cualquier fallo es «la BD no responde»
        return type(e).__name__


@app.get("/health")
async def health():
    """503 si la base de datos no responde o se cayó un hilo de fondo (antes respondía «ok» siempre, OBS-1)."""
    error_bd = await run_in_threadpool(_comprobar_bd)
    caidos = sorted(_hilos_esperados - {t.name for t in threading.enumerate()})
    cuerpo = {"status": "ok", "version": settings.APP_VERSION, "commit": commit_vigente()}
    if error_bd or caidos:
        cuerpo.update(status="error", base_de_datos=error_bd or "ok", hilos_caidos=caidos)
        return JSONResponse(cuerpo, status_code=503)
    return cuerpo
