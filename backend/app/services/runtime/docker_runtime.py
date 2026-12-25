"""Runtime de Squid cuando corre como contenedor Docker.

Es el modo por defecto y el que usan todas las instalaciones existentes. El
codigo de este fichero estaba antes repartido por `squid_service`; aqui no
cambia de comportamiento, solo de sitio.
"""

import logging
import os
import time
from pathlib import Path

import docker as docker_sdk
from docker.models.containers import Container

from app.config import settings

from .base import INTERNAL_SQUID_PORT, ProxyRuntime

logger = logging.getLogger(__name__)

# Nombre del servicio Squid dentro del docker-compose.yml (distinto del nombre
# del contenedor, que es SQUID_CONTAINER_NAME).
# Un unico exec que trae red, memoria y CPU. Las etiquetas evitan tener que
# adivinar que valor es cual por el orden de las lineas.
STATS_CMD = (
    "cat /proc/net/dev; "
    "echo '#CG#'; "
    'echo "memcur $(cat /sys/fs/cgroup/memory.current 2>/dev/null)"; '
    'echo "memmax $(cat /sys/fs/cgroup/memory.max 2>/dev/null)"; '
    "grep -h usage_usec /sys/fs/cgroup/cpu.stat 2>/dev/null; "
    "grep -h '^inactive_file ' /sys/fs/cgroup/memory.stat 2>/dev/null; "
    "grep -h MemTotal /proc/meminfo"
)


def get_docker_client():
    """Obtiene un cliente Docker usando el socket montado.

    timeout=600: el default de docker-py son 60s, y `container.exec_run()`
    para `squid -k parse`/`reconfigure` espera a que el comando termine
    DENTRO del contenedor -con una ACL de archivo de varios millones de
    dominios, Squid tarda en cargarla en memoria más que esos 60s (medido
    en pruebas: ~113s con ~5.9M dominios). Sin este margen, el cliente
    Docker cortaba la espera y el apply fallaba por timeout aunque Squid
    hubiera terminado de validar bien la configuración.
    """
    try:
        return docker_sdk.from_env(timeout=600)
    except Exception as e:
        logger.error(f"No se pudo conectar a Docker: {e}")
        return None


def project_dir() -> Path | None:
    """Directorio del proyecto (docker-compose.yml + .env), si esta montado.

    El compose monta este directorio en el contenedor del backend usando la
    MISMA ruta absoluta que tiene en el host. Esa igualdad no es un capricho:
    Docker Compose graba la ruta de trabajo en las etiquetas del contenedor, y
    si el backend la viera bajo otra ruta, cada `docker compose up -d` lanzado
    desde el host detectaria una diferencia y recrearia Squid sin motivo.
    """
    raw = os.environ.get("PROJECT_DIR", "").strip()
    if not raw:
        return None
    base = Path(raw)
    # `is_file()` NO se traga un EACCES: si algun directorio de la ruta no
    # tiene permiso de acceso para el usuario sin privilegios con el que
    # corre el backend (uid 999) -el caso tipico es haber clonado el
    # proyecto dentro de /root, que es 700-, esto lanzaba PermissionError y
    # tumbaba el `apply_squid_config` entero: el proxy se quedaba en el
    # arranque provisional (solo localhost) sin ningun error claro.
    # Confirmado en vivo (una VM de pruebas, 2026-09-10). Se degrada a "no
    # disponible": el reconfigure de Squid por el SDK no necesita esta ruta,
    # solo la sincronizacion del .env al cambiar el puerto -que ya avisa
    # aparte de que no pudo-. install.sh, por su lado, rechaza desde 0.24.6
    # una ruta de instalacion que el backend no pueda alcanzar.
    try:
        existe = (base / "docker-compose.yml").is_file()
    except OSError as e:
        logger.warning(
            f"No se puede acceder a {base}/docker-compose.yml ({e}). "
            "PROJECT_DIR queda como no disponible: revisa que el usuario del "
            "contenedor pueda atravesar toda la ruta (no clones en /root)."
        )
        return None
    return base if existe else None


class _PorNombre(Container):
    """Contenedor que se direcciona siempre por su nombre, nunca por id: el proxy del socket solo permite
    /containers/<nombre de Squid>/... (exec, restart, json), asi el backend no puede actuar sobre otro."""

    @property
    def id(self):
        return settings.SQUID_CONTAINER_NAME


class DockerRuntime(ProxyRuntime):
    """Controla el Squid que vive en el contenedor `SQUID_CONTAINER_NAME`."""

    name = "docker"

    # ------------------------------------------------------------------
    # Utilidades internas
    # ------------------------------------------------------------------
    def _container(self):
        client = get_docker_client()
        if not client:
            return None, "No se pudo conectar al daemon Docker"
        try:
            c = client.containers.get(settings.SQUID_CONTAINER_NAME)
            return _PorNombre(attrs=c.attrs, client=client, collection=client.containers), ""
        except Exception as e:
            return None, f"No se encontro el contenedor de Squid: {e}"

    @staticmethod
    def _wait_until_running(container, timeout: int = 60) -> bool:
        """Espera a que el contenedor vuelva a estar en marcha tras un reinicio.

        Un `restart()` devuelve el control antes de que el proceso este listo, y
        cualquier exec lanzado mientras tanto falla con 409 "is restarting".
        """
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                container.reload()
                if container.status == "running":
                    # Squid tarda un poco mas en abrir el puerto que el
                    # contenedor en pasar a "running".
                    time.sleep(2)
                    return True
            except Exception as e:
                logger.debug("Squid aún no responde: %s", e)
            time.sleep(1)
        return False

    # ------------------------------------------------------------------
    # Interfaz
    # ------------------------------------------------------------------
    def listen_port(self, desired_port: str) -> str:
        return INTERNAL_SQUID_PORT

    def sync_port_state(self, port: str) -> tuple[bool, str]:
        """El puerto publicado vive en el .env, que ahora escribe el servicio de actualizacion (DEP-3)."""
        from app.services import update_service
        return update_service.solicitar_puerto_proxy(port, forzar=False)

    def reconfigure(self) -> tuple[bool, str]:
        container, err = self._container()
        if not container:
            return False, err
        try:
            result = container.exec_run(["squid", "-k", "reconfigure"])
            output = result.output.decode("utf-8", errors="replace") if result.output else ""
        except Exception as e:
            logger.error(f"Error recargando Squid: {e}")
            return False, f"Error: {e}"

        if result.exit_code == 0:
            return True, "Squid reconfigurado correctamente"
        return False, f"Error (exit {result.exit_code}): {output}"

    def restart(self) -> tuple[bool, str]:
        container, err = self._container()
        if not container:
            return False, err
        try:
            container.restart(timeout=10)
            if not self._wait_until_running(container):
                return False, "Squid tarda en arrancar tras el reinicio"
            return True, "Squid reiniciado"
        except Exception as e:
            logger.error(f"Error reiniciando Squid: {e}")
            return False, f"Error: {e}"

    def parse_config(self, path: str) -> tuple[int, str]:
        container, err = self._container()
        if not container:
            raise RuntimeError(err)
        if container.status != "running":
            raise RuntimeError(
                "El contenedor de Squid no esta en ejecucion: no se puede validar"
            )
        result = container.exec_run(["squid", "-k", "parse", "-f", str(path)])
        output = result.output.decode("utf-8", errors="replace") if result.output else ""
        return result.exit_code, output

    def status(self) -> dict:
        status = {"running": False, "state": "unknown", "pid": None, "errors": []}
        container, err = self._container()
        if not container:
            status["errors"].append(err)
            return status
        try:
            status["running"] = container.status == "running"
            status["state"] = container.status
            container.reload()
            status["pid"] = container.attrs.get("State", {}).get("Pid")
        except Exception as e:
            status["errors"].append(str(e))
        return status

    def read_stats_raw(self) -> str:
        container, err = self._container()
        if not container:
            raise RuntimeError(err)
        return container.exec_run(["sh", "-c", STATS_CMD]).output.decode(
            "utf-8", errors="replace"
        )

    def cache_manager_report(self, report: str, port: str) -> tuple[bool, str]:
        # "port" (el que el ADMIN eligio en el panel) se ignora a proposito:
        # es el puerto PUBLICADO hacia fuera, no el que Squid escucha DENTRO
        # del contenedor -ver INTERNAL_SQUID_PORT, mismo criterio que
        # listen_port(). La peticion se hace con wget DENTRO del propio
        # contenedor de Squid (loopback interno, ya en la imagen) en vez de
        # por la red desde el backend: la IP de origen de una peticion desde
        # otro contenedor no matchea el ACL "localhost" del squid.conf
        # generado, y ensanchar ese ACL a la red interna de Docker seria
        # abrir un permiso nuevo -se evito a proposito.
        container, err = self._container()
        if not container:
            return False, err
        if container.status != "running":
            return False, "El contenedor de Squid no esta en ejecucion"
        resultado = container.exec_run([
            "wget", "-qO-", "--timeout=10",
            f"http://127.0.0.1:{INTERNAL_SQUID_PORT}/squid-internal-mgr/{report}",
        ])
        salida = resultado.output.decode("utf-8", errors="replace") if resultado.output else ""
        if resultado.exit_code != 0:
            return False, f"wget dentro del contenedor de Squid fallo: {salida or resultado.exit_code}"
        return True, salida

    def disconnect_client(self, ip: str) -> tuple[bool, str]:
        # No implementado en Docker a proposito, no por falta de tiempo: la
        # imagen de Squid no trae el comando 'conntrack' instalado, y aunque
        # lo trajera, el contenedor no corre con la capacidad NET_ADMIN que
        # conntrack -D necesita para de verdad borrar una entrada de la
        # tabla de conexiones del kernel -sumar esa capacidad es una
        # decision de seguridad del despliegue, no algo para activar en
        # silencio desde una funcion que dice "terminar una conexion".
        # Mejor decir la verdad que fingir que funciona y no cortar nada.
        return False, (
            "Terminar una conexión no está disponible en modo Docker todavía: "
            "requiere instalar 'conntrack' en la imagen de Squid y darle la "
            "capacidad NET_ADMIN al contenedor, algo que no viene activado "
            "por defecto. En una instalación nativa sí funciona."
        )

    def verify_port(self, expected_port: str) -> tuple[bool | None, str]:
        """Comprueba que Docker publica de verdad el puerto que Squid escucha.

        Devuelve `None` (no `False`) cuando la comprobacion en si no se pudo
        completar -daemon Docker inalcanzable, contenedor momentaneamente no
        localizable, error de API-: son fallos transitorios, no un desajuste
        real de puerto, y quien llama no debe confundirlos. Antes ambos casos
        devolvian `False` por igual, y un simple hipo del daemon durante un
        `reconfigure` largo (p. ej. cargando una ACL de archivo grande) se leia
        como «cambio el puerto», disparando una recreacion completa del
        contenedor -corte real de servicio- sin que el puerto hubiera cambiado
        en absoluto.
        """
        container, err = self._container()
        if not container:
            return None, err
        try:
            container.reload()
            bindings = container.attrs.get("HostConfig", {}).get("PortBindings") or {}
            published = {
                b.get("HostPort")
                for binds in bindings.values() if binds
                for b in binds
            }
        except Exception as e:
            return None, f"No se pudo comprobar el puerto publicado: {e}"

        if expected_port in published:
            return True, f"Docker publica el puerto {expected_port}"
        return False, (
            f"Squid escucha en el puerto {expected_port} pero Docker publica "
            f"{sorted(p for p in published if p) or 'ninguno'}: el proxy no sera "
            f"accesible desde fuera."
        )

    def apply_port(self, new_port: str) -> tuple[bool, str]:
        """Pide al servicio de actualizacion (root, fuera del backend) que publique el puerto nuevo.

        Auditoria 2026-12-24, DEP-3: recrear el contenedor exige crear contenedores en Docker, y el proxy del
        socket no distingue uno legitimo de uno privilegiado con / montado. El backend ya no puede crearlos:
        deja la peticion en .update_state.json y el servicio `updater` (cada ~20 s) ajusta PROXY_PORT en el
        .env y recrea Squid con Docker Compose.
        """
        from app.services import update_service
        return update_service.solicitar_puerto_proxy(new_port, forzar=True)

