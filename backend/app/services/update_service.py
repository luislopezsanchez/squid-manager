"""Comprobación y aplicación de actualizaciones de SquidManager, consultando
el repositorio de GitHub del proyecto.

Diseño deliberado, no accidental -léase antes de tocar este archivo-:

- **Nativo y Docker, con el mismo diseño de fondo.** En ningún modo este
  proceso ejecuta la actualización real con privilegios: solo lee GitHub
  (sin credenciales, tráfico saliente) y escribe un archivo de estado
  (`.update_state.json`, en el árbol del proyecto -en Docker, el mismo
  volumen que ya está montado en el mismo path dentro y fuera del
  contenedor, ver `docker-compose.yml`-). Un temporizador de systemd EN EL
  HOST (`autoupdate-check.sh` para nativo, `docker-autoupdate-check.sh`
  para Docker) es quien de verdad decide y aplica, sin confiar en haber
  sido invocado con legitimidad: vuelve a comprobar por su cuenta si
  corresponde actualizar antes de tocar nada. Aprobar una actualización
  "para ahora" solo adelanta cuándo ese script se fija si debe actuar,
  nunca le dice qué hacer -y en Docker, ni siquiera eso: el backend no
  tiene forma de tocar systemd desde dentro del contenedor, así que ahí se
  espera al próximo tic del temporizador (hasta 1 minuto), sin el "empujón"
  inmediato que sí tiene nativo vía sudo.

- **La web nunca ejecuta nada con privilegios.** En nativo, la única
  llamada con `sudo` invoca un script fijo, sin argumentos variables
  (`autoupdate-check.sh`). En Docker, el backend ni siquiera intenta
  eso -no hay sudo hacia el host desde dentro de un contenedor-, solo
  escribe el archivo de estado y confía en el temporizador del host.

- **El estado vive en un archivo, no en la base de datos.** El script que
  aplica la actualización corre como root, sin las credenciales de Postgres
  del backend (que además son deliberadamente no-superusuario). Depender de
  la base de datos para esto acopla el mecanismo que arregla el sistema a
  una pieza (Postgres) que podría ser justo la que está fallando. Un
  archivo JSON, con escritura atómica (temporal + rename), es lo mínimo que
  hace falta y sobrevive a cualquier problema de la base.
"""

import json
import logging
import os
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

from app.config import settings
from app.database import SessionLocal
from app.models.update_config import UpdateConfig
from app.services.runtime.native_runtime import _sudo_prefix
from app.utils import utcnow

logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent

REPO = "luislopezsanchez/squid-manager"
GITHUB_API = "https://api.github.com"

# Script fijo, sin argumentos: es la única orden que /etc/sudoers.d/squidmanager
# le permite correr como root a este proceso. Nunca cambia entre versiones a
# propósito -si algún día necesita parámetros, deben ir en el archivo de
# estado que el propio script lee, jamás en la línea de sudo-.
SCRIPT_TRIGGER = "/usr/local/lib/squidmanager/autoupdate-check.sh"

# Unidad transient que lanza ese script para la actualización real -ver
# autoupdate-check.sh-, usada aquí solo para poder mostrar "en curso" sin
# esperar al próximo tic del temporizador.
UNIDAD_APLICACION = "squidmanager-autoupdate-run"


class UpdateServiceError(Exception):
    """Error al comprobar o gestionar una actualización, para mostrar al admin."""


def _iso(dt: datetime) -> str:
    """ISO 8601 con sufijo Z explícito: las fechas del proyecto son naive-UTC

    (ver app/utils/timeutil.py), y sin marca de zona un `date -d` de bash
    -que es quien lee este archivo del lado del script privilegiado- las
    interpretaría como hora LOCAL del servidor, no UTC. Ambiguo incluso
    aunque hoy coincidan (todo el parque corre en UTC): mejor explícito.
    """
    return dt.isoformat() + "Z"


def _es_nativo() -> bool:
    return settings.DEPLOY_MODE.strip().lower() == "native"


def _raiz_proyecto() -> Path:
    """Directorio del proyecto en el HOST, tal como lo ve este proceso.

    Nativo: el árbol donde vive el código. Docker: el código corre en /app (dentro de la imagen,
    sin `.git` ni nada compartido con el host), pero el proyecto se monta en la MISMA ruta que
    tiene en el host (`PROJECT_DIR`, ver docker-compose.yml): ahí están el `.git` y el único
    lugar donde el temporizador del host puede leer lo que escribe este proceso. Usar /app
    (como se hacía) dejaba el archivo de estado dentro del contenedor: el temporizador del
    host nunca veía la aprobación y la actualización desde la web no se aplicaba jamás.
    """
    if not _es_nativo():
        p = os.environ.get("PROJECT_DIR", "")
        if p and Path(p).is_dir():
            return Path(p)
    return BACKEND_DIR.parent


MENSAJE_IMAGENES = (
    "Esta instalación usa imágenes de Docker ya construidas (install-imagenes.sh) y no tiene copia del "
    "código, así que no se actualiza desde aquí. Actualiza con: cd /opt/squid-manager && "
    "docker compose pull && docker compose up -d"
)


def instalacion_por_imagenes() -> bool:
    """Docker sin copia del repositorio (`.git`) en el proyecto montado: la instalación se hizo con
    install-imagenes.sh y se actualiza descargando imágenes nuevas, no con git."""
    return (not _es_nativo()) and not (_raiz_proyecto() / ".git").exists()


def _ruta_estado() -> Path:
    # Docker: en la raíz del proyecto (el entrypoint le da a ese directorio dueño al usuario del
    # backend, así que puede crear y renombrar archivos ahí); backend/ pertenece a root.
    if _es_nativo():
        return BACKEND_DIR / ".update_state.json"
    return _raiz_proyecto() / ".update_state.json"


ESTADO_PATH = _ruta_estado()


def _rama_actual() -> str:
    """Rama que este checkout tiene desactivada -mismo truco que ya usa

    main.py para el commit desplegado: `git branch --show-current` sobre el
    propio repo, sin persistir nada nuevo en .env.
    """
    try:
        r = subprocess.run(
            ["git", "branch", "--show-current"],
            cwd=_raiz_proyecto(), capture_output=True, text=True, timeout=3,
        )
        rama = r.stdout.strip()
        return rama if r.returncode == 0 and rama else "main"
    except Exception:
        return "main"


def _commit_actual() -> str:
    try:
        r = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=_raiz_proyecto(), capture_output=True, text=True, timeout=3,
        )
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def _git(*args: str, timeout: int = 5) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(["git", *args], cwd=_raiz_proyecto(), capture_output=True, text=True, timeout=timeout,
                              env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except Exception:
        return None


def _remoto_git(rama: str) -> str:
    """Punta de la rama en el `origin` de ESTE checkout: lo que la actualizacion va a aplicar de verdad (puede no
    ser GitHub: un fork, un espejo interno, el origen local del E2E). Vacio si git no puede (sin git, sin red)."""
    r = _git("ls-remote", "origin", f"refs/heads/{rama}", timeout=20)
    sha = r.stdout.split()[0] if r and r.returncode == 0 and r.stdout.strip() else ""
    return sha if len(sha) == 40 and all(c in "0123456789abcdef" for c in sha) else ""


def _ya_instalado(remoto: str) -> bool:
    """El commit remoto ya esta en la historia local (igual o por detras de lo instalado): no hay nada que aplicar,
    y aprobarlo seria volver atras."""
    r = _git("merge-base", "--is-ancestor", remoto, "HEAD")
    return bool(r) and r.returncode == 0


def _estado_por_defecto() -> dict:
    return {
        "check": {
            "last_checked_at": None,
            "local_commit": None,
            "remote_commit": None,
            "update_available": False,
            "commits": [],
            "last_check_error": None,
        },
        "request": {
            "approved": False,
            "scheduled_at": None,
            "requested_by": None,
            "requested_at": None,
        },
        # Cambio del puerto publicado del proxy: lo pide el backend y lo aplica el servicio de actualizacion,
        # que es quien puede recrear contenedores (auditoria 2026-12-24, DEP-3).
        "proxy_port": {
            "port": None,
            "status": None,  # None | "pending" | "ok" | "error"
            "requested_at": None,
            "finished_at": None,
            "message": None,
        },
        "apply": {
            "status": None,  # None | "running" | "ok" | "error"
            "started_at": None,
            "finished_at": None,
            "commit": None,
            "log_tail": None,
        },
    }


def leer_estado() -> dict:
    if not ESTADO_PATH.exists():
        return _estado_por_defecto()
    try:
        datos = json.loads(ESTADO_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return _estado_por_defecto()
    # Completa con los valores por defecto cualquier clave que falte -por
    # ejemplo, tras sumar un campo nuevo en una versión futura- en vez de
    # fallar con un KeyError.
    base = _estado_por_defecto()
    for seccion in base:
        base[seccion].update(datos.get(seccion, {}))
    return base


def _escribir_estado(estado: dict) -> None:
    """Escritura atómica: temporal + rename, mismo patrón que ya usa

    consolidate-monthly-logs.sh para no dejar el archivo a medias si el
    proceso se corta a mitad de escritura.
    """
    contenido = json.dumps(estado, ensure_ascii=False, indent=2) + "\n"
    tmp = ESTADO_PATH.with_suffix(".json.tmp")
    try:
        tmp.write_text(contenido, encoding="utf-8")
        os.replace(tmp, ESTADO_PATH)
    except PermissionError:
        # El directorio del backend puede no ser escribible por el usuario del servicio (pasa si
        # quedó como propiedad de root) aunque el propio archivo de estado sí lo sea: no se puede
        # crear el temporal, pero sí reescribir el archivo en su sitio. Sin esto, cada comprobación
        # de actualizaciones fallaba en el registro con «Permission denied».
        ESTADO_PATH.write_text(contenido, encoding="utf-8")


def _unidad_en_curso() -> bool:
    """Consulta de solo lectura -`systemctl is-active` no requiere sudo-,

    para poder mostrar "en curso" en el panel sin esperar al próximo tic
    del temporizador que confirma el resultado final.
    """
    try:
        r = subprocess.run(
            ["systemctl", "is-active", UNIDAD_APLICACION],
            capture_output=True, text=True, timeout=3,
        )
        return r.stdout.strip() == "active"
    except Exception:
        return False


# Si una aprobación sigue esperando bastante más de lo que el temporizador
# debería tardar en notarla (1 minuto, con margen), algo no anda bien -el
# temporizador caído, sudoers roto, etc.-. No se cancela sola (podría ser
# solo un tic lento) pero sí se avisa, en vez de dejar "programada" para
# siempre sin ninguna pista de que algo falla.
_MARGEN_DEMORA_SEGUNDOS = 3 * 60


# El temporizador del host anota la hora en este archivo en CADA tic (cada minuto, ver
# docker-autoupdate-check.sh y autoupdate-check.sh). El panel lo lee para saber si hay alguien
# recogiendo las órdenes: sin esto, «Actualizar ahora» en un servidor sin temporizador (p. ej.
# desplegado a mano con `git pull` + `docker compose`, sin install.sh) esperaba en silencio.
_MARGEN_LATIDO_SEGUNDOS = 3 * 60


def _ruta_latido() -> Path:
    return ESTADO_PATH.parent / ".update_heartbeat"


def estado_temporizador() -> dict:
    """Estado del temporizador del host: `activo`, `detenido` (hubo latidos pero dejaron de
    llegar), `no_detectado` (nunca hubo, o el archivo no se puede leer) o `no_aplica` (Docker con
    imágenes ya construidas: se actualiza descargando imágenes, no con este mecanismo)."""
    if instalacion_por_imagenes():
        return {"estado": "no_aplica", "ultimo_latido": None}
    try:
        ultimo = int(_ruta_latido().read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return {"estado": "no_detectado", "ultimo_latido": None}
    ultimo_iso = _iso(datetime.fromtimestamp(ultimo, timezone.utc).replace(tzinfo=None))
    vivo = time.time() - ultimo <= _MARGEN_LATIDO_SEGUNDOS
    return {"estado": "activo" if vivo else "detenido", "ultimo_latido": ultimo_iso}


def estado_actual() -> dict:
    estado = leer_estado()
    if estado["apply"]["status"] == "running" and not _unidad_en_curso():
        # El temporizador (cada 1 min) va a terminar de confirmar el
        # resultado igual, pero si la unidad ya no está activa el dato ya no
        # sirve como "en curso" -mejor decir "verificando" que mentir con un
        # estado viejo mientras se espera el próximo tic.
        estado["apply"] = dict(estado["apply"], status="verificando")

    programado = estado["request"].get("scheduled_at")
    if estado["request"].get("approved") and programado and estado["apply"]["status"] not in ("running", "verificando"):
        try:
            vencido_hace = (utcnow() - datetime.fromisoformat(programado.replace("Z", ""))).total_seconds()
            estado["request"]["atrasada"] = vencido_hace > _MARGEN_DEMORA_SEGUNDOS
        except ValueError:
            estado["request"]["atrasada"] = False
    else:
        estado["request"]["atrasada"] = False

    estado["temporizador"] = estado_temporizador()
    # Dónde está el proyecto en el servidor: el panel lo usa para mostrar el comando exacto de reparación.
    estado["proyecto_dir"] = str(_raiz_proyecto())
    return estado


def comprobar_actualizacion() -> dict:
    """Consulta GitHub y actualiza la sección "check" del estado.

    Sin privilegios, sin credenciales: la API de commits/compare de un repo
    público no las necesita, y funciona igual en nativo y en Docker -acá
    todavía no hay que tocar nada del sistema, solo leer GitHub y comparar
    contra `git rev-parse HEAD` del propio checkout. Falla de forma
    silenciosa hacia el estado (se guarda el error, no se lanza al
    llamador) porque la puede llamar tanto un admin a mano como el hilo de
    fondo cada varias horas, y una falla de red pasajera no debería verse
    como un error del panel.
    """

    estado = leer_estado()
    if instalacion_por_imagenes():
        estado["check"] = {
            "last_checked_at": _iso(utcnow()), "local_commit": None, "remote_commit": None,
            "update_available": False, "commits": [], "last_check_error": MENSAJE_IMAGENES,
        }
        _escribir_estado(estado)
        return estado
    local = _commit_actual()
    rama = _rama_actual()

    try:
        # El commit a ofrecer sale del origin del propio checkout (ver _remoto_git); GitHub queda como respaldo y
        # para la lista de cambios. Antes salia siempre de GitHub, y una instalacion por delante de GitHub (un
        # fork, commits locales) ofrecia -y con SUP-1 fijaba- un commit ANTERIOR al instalado.
        remoto = _remoto_git(rama)
        with httpx.Client(timeout=15, headers={"Accept": "application/vnd.github+json"}) as cliente:
            if not remoto:
                r = cliente.get(f"{GITHUB_API}/repos/{REPO}/commits/{rama}")
                r.raise_for_status()
                remoto = r.json()["sha"]

            commits = []
            if local and remoto and local != remoto and not _ya_instalado(remoto):
                cmp = cliente.get(f"{GITHUB_API}/repos/{REPO}/compare/{local}...{remoto}")
                if cmp.status_code == 200:
                    for c in cmp.json().get("commits", [])[-30:]:
                        mensaje = c.get("commit", {}).get("message", "").split("\n")[0]
                        commits.append({"sha": c.get("sha", "")[:7], "message": mensaje})
                    commits.reverse()  # mas reciente primero

        estado["check"] = {
            "last_checked_at": _iso(utcnow()),
            "local_commit": local[:7] if local else None,
            "remote_commit": remoto[:7] if remoto else None,
            "remote_sha": remoto,  # SHA completo: la aprobacion lo fija (auditoria 2026-12-24, SUP-1)
            "update_available": bool(local and remoto and local != remoto and not _ya_instalado(remoto)),
            "commits": commits,
            "last_check_error": None,
        }
    except httpx.HTTPError as e:
        estado["check"]["last_checked_at"] = _iso(utcnow())
        estado["check"]["last_check_error"] = str(e)
        logger.warning(f"No se pudo comprobar actualizaciones en GitHub: {e}")

    _escribir_estado(estado)
    return estado



# Margen de tolerancia para "en el pasado": "ahora" se calcula en el
# frontend, viaja por la red y se procesa acá unos milisegundos (a veces
# uno o dos segundos) más tarde -sin este margen, la propia opción "ahora"
# se rechazaría a sí misma por llegar ya "vencida"-. Cualquier fecha más
# vieja que esto sí es un error real del usuario (una fecha pasada de
# verdad), no un artefacto de la latencia de la petición.
_TOLERANCIA_PASADO_SEGUNDOS = 30


def aprobar_actualizacion(admin_username: str, programado_para: datetime | None) -> dict:
    """Deja aprobada una actualización, para ahora (`programado_para=None`)

    o para una fecha/hora futura. Nunca ejecuta nada con privilegios por sí
    misma: en nativo, dispara -con el único comando fijo que permite
    sudoers- el script que confirma la condición y recién ahí actúa; si la
    fecha es futura, ese disparo inmediato no hace nada todavía (el script
    vuelve a comprobar por su cuenta), pero evita el peor caso de esperar
    hasta el próximo tic del temporizador para una hora ya vencida o a
    punto de cumplirse. En Docker no hay ningún disparo posible desde acá
    (no hay sudo hacia el host desde dentro del contenedor): el
    temporizador del host la nota solo, en menos de un minuto.
    """
    estado = leer_estado()
    if estado["apply"]["status"] in ("running", "verificando"):
        raise UpdateServiceError("Ya hay una actualización en curso.")

    ahora = utcnow()
    if programado_para is not None:
        diferencia = (ahora - programado_para).total_seconds()
        if diferencia > _TOLERANCIA_PASADO_SEGUNDOS:
            raise UpdateServiceError(
                "La fecha y hora elegidas ya pasaron. Elegí un momento futuro, o dejalo "
                "en blanco para aplicar ahora mismo."
            )

    check = estado.get("check") or {}
    estado["request"] = {
        "approved": True,
        # Se aplica exactamente lo que se ofrecio, no lo que se suba a la rama entre la aprobacion y la hora
        # programada (auditoria 2026-12-24, SUP-1).
        "commit": check.get("remote_sha") if check.get("update_available") else None,
        "scheduled_at": _iso(programado_para or ahora),
        "requested_by": admin_username,
        "requested_at": _iso(ahora),
    }
    _escribir_estado(estado)

    # Solo nativo: en Docker no hay sudo hacia el host desde el contenedor,
    # así que no hay nada que disparar -el temporizador del host la nota
    # solo en su próximo tic (hasta 1 minuto), ver la nota de diseño arriba.
    if _es_nativo():
        _disparar_verificacion_inmediata()

    return estado


def cancelar_actualizacion() -> dict:
    estado = leer_estado()
    if estado["apply"]["status"] in ("running", "verificando"):
        raise UpdateServiceError("La actualización ya está en curso; no se puede cancelar.")
    estado["request"] = _estado_por_defecto()["request"]
    _escribir_estado(estado)
    return estado


def _disparar_verificacion_inmediata() -> None:
    """Adelanta el chequeo del script privilegiado, en vez de esperar hasta

    1 minuto al próximo tic del temporizador. `sudo -n` (sin pedir
    contraseña interactiva): si la regla de sudoers no está o no coincide
    exactamente, falla rápido en vez de colgarse esperando una contraseña
    que nadie va a escribir.
    """
    try:
        # Mismo prefijo que ya usa native_runtime.py para hablar con Squid:
        # "sudo -n", vacío si este proceso ya es root (despliegue atípico).
        r = subprocess.run(
            _sudo_prefix() + [SCRIPT_TRIGGER],
            capture_output=True, text=True, timeout=10,
        )
        if r.returncode != 0:
            logger.warning(
                f"No se pudo disparar la actualización inmediata (sudo devolvió {r.returncode}): "
                f"{r.stderr.strip()}. El temporizador la aplicará de todos modos en el próximo minuto."
            )
    except Exception as e:
        logger.warning(f"No se pudo disparar la actualización inmediata: {e}. El temporizador la aplicará igual.")


# Cada 6 horas: frecuente para notar una actualización el mismo día que se
# publica, sin martillar la API de GitHub -pública, sin autenticar, con un
# límite de 60 peticiones/hora POR IP que comparten todas las instalaciones
# detrás del mismo NAT-.
_INTERVALO_COMPROBACION = 6 * 60 * 60
# Primera comprobación a poco de arrancar, no inmediata: si el backend
# arranca en un boot con la red todavía inicializando, mejor no sumar un
# fallo de DNS al arranque.
_PRIMERA_ESPERA = 60


def _checker_loop():
    time.sleep(_PRIMERA_ESPERA)
    while True:
        try:
            db = SessionLocal()
            try:
                config = db.query(UpdateConfig).first()
            finally:
                db.close()

            if not config or config.check_enabled:
                comprobar_actualizacion()
        except Exception as e:
            logger.error(f"Error comprobando actualizaciones de SquidManager: {e}")

        time.sleep(_INTERVALO_COMPROBACION)


def start_update_checker():
    """Arranca el hilo de fondo una sola vez, al iniciar el backend.

    Mismo patrón que start_syslog_forwarder(): hilo daemon, el propio bucle
    relee la configuración en cada vuelta.
    """
    thread = threading.Thread(target=_checker_loop, name="update-checker", daemon=True)
    thread.start()


def solicitar_puerto_proxy(puerto: str, forzar: bool) -> tuple[bool, str]:
    """Deja pedido al servicio de actualizacion que el proxy se publique en `puerto` (DEP-3).

    Sin `forzar` (cada «Aplicar cambios») no se repite una peticion ya hecha para ese puerto; con `forzar`
    (el puerto publicado no coincide) se vuelve a pedir salvo que ya haya una pendiente.
    """
    puerto = str(puerto).strip()
    if not puerto.isdigit() or not 1 <= int(puerto) <= 65535:
        return False, f"Puerto no valido: {puerto!r}"
    estado = leer_estado()
    actual = estado["proxy_port"]
    if actual.get("port") == puerto and (actual.get("status") == "pending" or (actual.get("status") == "ok" and not forzar)):
        return True, f"Puerto {puerto}: pendiente, lo aplica el servicio de actualizacion en unos segundos"
    estado["proxy_port"] = {"port": puerto, "status": "pending", "requested_at": _iso(utcnow()),
                            "finished_at": None, "message": None}
    _escribir_estado(estado)
    return True, (f"Puerto {puerto}: el servicio de actualizacion recrea el contenedor de Squid en unos segundos "
                  "(si no cambia, revisa: docker logs squidmgr-updater)")
