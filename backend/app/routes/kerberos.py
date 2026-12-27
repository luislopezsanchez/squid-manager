"""Rutas de configuración de Kerberos (autenticación Negotiate contra AD)."""

import io
import re
import logging
import zipfile
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import Response
from jinja2 import Environment, FileSystemLoader
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.admin import Admin
from app.models.audit_log import AuditLog
from app.models.kerberos_config import KerberosConfig
from app.services.auth_service import get_current_admin, require_writer, require_superadmin
from app.services.config_state import mark_dirty
from app.services.kerberos_service import validar_keytab
from app.services.squid_names import validate_value
from app.utils import utcnow

logger = logging.getLogger(__name__)
router = APIRouter()

# El realm y el FQDN acaban dentro de un script de PowerShell que un administrador del dominio ejecuta
# con privilegios, y dentro de `auth_param negotiate -s HTTP/fqdn@REALM`: solo se admiten los
# caracteres que un realm o un nombre de host DNS tienen de verdad.
_RE_REALM = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,254}")
_RE_FQDN = re.compile(r"[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*")


def _validar_realm_fqdn(realm: str | None, fqdn: str | None) -> None:
    if realm and not _RE_REALM.fullmatch(realm):
        raise HTTPException(400, detail="El realm de Kerberos solo puede tener letras, números, puntos, guiones y guiones bajos.")
    if fqdn and not _RE_FQDN.fullmatch(fqdn):
        raise HTTPException(400, detail="El FQDN del proxy no es un nombre de host válido (letras, números, guiones y puntos).")

TEMPLATE_DIR = Path(__file__).parent.parent / "templates"

# Un keytab real pesa unos pocos KB (una entrada por combinación de principal
# y tipo de cifrado). Este tope solo evita que alguien suba un archivo enorme
# por error o a propósito.
MAX_KEYTAB_BYTES = 256 * 1024


def _obtener_o_crear(db: Session) -> KerberosConfig:
    config = db.query(KerberosConfig).first()
    if not config:
        config = KerberosConfig(id=1)
        db.add(config)
        db.commit()
        db.refresh(config)
    return config


class KerberosConfigIn(BaseModel):
    enabled: bool = False
    realm: str | None = None
    proxy_fqdn: str | None = None
    children: int = Field(10, ge=1, le=64)
    startup: int | None = Field(None, ge=0, le=64)
    idle: int | None = Field(None, ge=0, le=64)
    strip_realm: bool = False


@router.get("/config")
def get_config(
    db: Session = Depends(get_db),
    _: Admin = Depends(get_current_admin),
):
    """Configuración actual. El keytab nunca se devuelve, solo si hay uno."""
    config = _obtener_o_crear(db)
    return {
        "enabled": config.enabled,
        "realm": config.realm or "",
        "proxy_fqdn": config.proxy_fqdn or "",
        "children": config.children,
        "startup": config.startup,
        "idle": config.idle,
        "strip_realm": config.strip_realm,
        "keytab_uploaded": bool(config.keytab_data),
        "keytab_filename": config.keytab_filename or "",
        "keytab_uploaded_at": config.keytab_uploaded_at,
    }


@router.put("/config")
def update_config(
    data: KerberosConfigIn,
    db: Session = Depends(get_db),
    current_admin: Admin = Depends(require_superadmin),
):
    """Guarda realm y FQDN. El keytab se sube aparte, en /keytab.

    No se comprueba aquí que el keytab funcione de verdad: eso solo se puede
    saber en el momento en que un cliente real presenta un ticket. Al aplicar
    se valida al menos que el archivo tenga la forma de un keytab.
    """
    # Ambos van tal cual en la directiva auth_param negotiate (-s HTTP/fqdn@REALM):
    # sin esto, un salto de línea en cualquiera de los dos inyecta una
    # directiva arbitraria en el squid.conf generado.
    realm = validate_value(data.realm, field="realm de Kerberos") if data.realm else None
    proxy_fqdn = validate_value(data.proxy_fqdn, field="FQDN del proxy") if data.proxy_fqdn else None
    _validar_realm_fqdn(realm, proxy_fqdn)

    if data.enabled and not (realm and proxy_fqdn):
        raise HTTPException(
            400,
            detail="Para activar Kerberos hacen falta el realm y el FQDN del proxy.",
        )

    # Mismo requisito que exige `auth_param ... children N startup=S idle=I`
    # en Squid: S e I son una partición de N, no valores libres -pasarle
    # startup=8 idle=0 con children=5 hace que Squid rechace la directiva al
    # arrancar, con un error que no explica la causa desde el panel.
    if data.startup is not None and data.startup > data.children:
        raise HTTPException(400, detail="'startup' no puede ser mayor que 'children'.")
    if data.idle is not None and data.idle > data.children:
        raise HTTPException(400, detail="'idle' no puede ser mayor que 'children'.")

    config = _obtener_o_crear(db)
    config.enabled = data.enabled
    config.realm = realm.upper() if realm else None
    config.proxy_fqdn = proxy_fqdn.lower() if proxy_fqdn else None
    config.children = data.children
    config.startup = data.startup
    config.idle = data.idle
    config.strip_realm = data.strip_realm
    db.add(AuditLog(
        admin_id=current_admin.id, admin_username=current_admin.username,
        action="update", entity="kerberos_config", entity_id=config.id,
        new_value=(
            f"enabled={config.enabled} realm={config.realm} proxy_fqdn={config.proxy_fqdn} "
            f"children={config.children} startup={config.startup} idle={config.idle} "
            f"strip_realm={config.strip_realm}"
        ),
    ))
    db.commit()
    mark_dirty()

    logger.info("Kerberos %s", "activado" if config.enabled else "desactivado")
    return {"status": "ok"}


# Windows Server bloquea por defecto cualquier .ps1 sin firma digital, se
# haya descargado o copiado por USB ("no se puede cargar el archivo... no
# esta firmado digitalmente"): la primera versión de este endpoint solo
# entregaba el .ps1 y el usuario se topó justo con eso. Un .cmd no tiene esa
# restricción -PowerShell solo la aplica a sus propios .ps1-, así que se
# entrega como lanzador junto al script, dentro de un .zip. No cambia la
# política de ejecución del sistema: el -ExecutionPolicy Bypass de abajo
# aplica solo a este proceso de powershell.exe, una vez.
_LAUNCHER_CMD = """@echo off
REM Lanzador de kerberos-ad-setup.ps1 -- generado por SquidManager.
REM
REM Windows bloquea por defecto cualquier .ps1 sin firma digital (mensaje
REM "no esta firmado digitalmente"), venga de donde venga. Este .cmd no
REM cambia la politica de ejecucion del sistema: el -ExecutionPolicy Bypass
REM de abajo aplica solo a esta ejecucion de powershell.exe, una vez.
REM
REM Revisa el contenido de kerberos-ad-setup.ps1 antes de correr esto, igual
REM que revisarias cualquier script que va a correr con permisos de
REM administrador de dominio.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0kerberos-ad-setup.ps1" %*
pause
"""


@router.get("/ad-setup-script")
def get_ad_setup_script(
    db: Session = Depends(get_db),
    _: Admin = Depends(require_writer),
):
    """Genera un .zip con el script para preparar el Active Directory y un
    lanzador .cmd, con Realm y FQDN ya completados con lo que hay guardado en
    el panel. Evita dos problemas reales, no hipotéticos: copiar el script de
    la documentación y olvidarse de cambiar el realm/FQDN de ejemplo, y el
    bloqueo por defecto de Windows a cualquier .ps1 sin firma digital (ver
    `_LAUNCHER_CMD` arriba).

    No incluye ninguna contraseña ni credencial: la cuenta de servicio y el
    keytab se generan en el propio AD al correr el script, y este endpoint no
    sabe ni pregunta nada sobre ellos.
    """
    config = _obtener_o_crear(db)
    if not config.realm or not config.proxy_fqdn:
        raise HTTPException(
            400,
            detail="Completa y guarda Realm y FQDN del proxy antes de generar el script.",
        )

    # Un nombre fijo y distintivo, no el primer segmento del FQDN
    # (proxy.empresa.com -> "proxy"): un nombre tan genérico como "proxy"
    # choca fácil con algo que ya exista en el AD por otro motivo -visto en
    # una prueba real: "ya existe" al crear, pero ktpass no podía resolverlo
    # después, señal de que ese "proxy" no era la cuenta de servicio que el
    # script esperaba-. Editable con -NombreCuenta al correr el script si el
    # AD del cliente tiene su propia convención (SamAccountName admite hasta
    # 20 caracteres: "svc-squidmanager" deja margen).
    nombre_sugerido = "svc-squidmanager"

    # Defensa en profundidad: lo guardado antes de esta validación (o escrito en la BD a mano) tampoco
    # llega al script.
    _validar_realm_fqdn(config.realm, config.proxy_fqdn)

    env = Environment(loader=FileSystemLoader(str(TEMPLATE_DIR)))  # noqa: S701 - genera configuración de Squid/Kerberos, no HTML
    template = env.get_template("kerberos_ad_setup.ps1.j2")
    contenido_ps1 = template.render(
        realm=config.realm,
        proxy_fqdn=config.proxy_fqdn,
        nombre_cuenta_sugerido=nombre_sugerido,
        generado_en=utcnow().strftime("%Y-%m-%d %H:%M UTC"),
    )

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        # Con BOM: PowerShell 5.1 (el que trae Windows Server por defecto)
        # asume la codepage ANSI/OEM del sistema al leer un .ps1 sin BOM, y
        # las tildes/ñ de los comentarios y los Write-Host salen mal en la
        # consola. No afecta la ejecución -son cadenas literales y
        # comentarios-, pero un script para un admin de Windows no debería
        # salir así.
        zf.writestr("kerberos-ad-setup.ps1", contenido_ps1.encode("utf-8-sig"))
        # Sin acentos a propósito: un .cmd interpreta su propio texto con la
        # codepage OEM de la consola, no UTF-8, y una tilde mal traducida
        # ahí sí puede romper una línea de REM en algunas code pages.
        zf.writestr("Ejecutar.cmd", _LAUNCHER_CMD.encode("ascii"))

    return Response(
        buffer.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="kerberos-ad-setup.zip"'},
    )


@router.post("/keytab")
async def upload_keytab(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_admin: Admin = Depends(require_superadmin),
):
    """Sube el archivo .keytab generado por el administrador del AD del cliente.

    SquidManager no genera este archivo ni pide credenciales de dominio: crear
    la cuenta de equipo en el AD (msktutil o equivalente) es una operación que
    hace el propio cliente, fuera de este panel.
    """
    data = await file.read(MAX_KEYTAB_BYTES + 1)  # nunca más del límite en memoria
    if len(data) > MAX_KEYTAB_BYTES:
        raise HTTPException(413, detail=f"El archivo supera el máximo de {MAX_KEYTAB_BYTES // 1024} KB.")

    valido, mensaje = validar_keytab(data)
    if not valido:
        raise HTTPException(400, detail=mensaje)

    config = _obtener_o_crear(db)
    config.keytab_data = data
    config.keytab_filename = file.filename
    config.keytab_uploaded_at = utcnow()
    # Nunca el contenido del keytab -es una credencial de la cuenta de equipo
    # del AD del cliente-, solo el nombre de archivo y el tamaño.
    db.add(AuditLog(
        admin_id=current_admin.id, admin_username=current_admin.username,
        action="update", entity="kerberos_keytab", entity_id=config.id,
        new_value=f"keytab subido: {file.filename} ({len(data)} bytes)",
    ))
    db.commit()
    mark_dirty()

    logger.info("Keytab de Kerberos subido (%s, %d bytes)", file.filename, len(data))
    return {"status": "ok", "message": "Keytab guardado. Pulsa «Aplicar cambios» para activarlo."}


@router.delete("/keytab")
def delete_keytab(
    db: Session = Depends(get_db),
    current_admin: Admin = Depends(require_superadmin),
):
    """Quita el keytab actual. Kerberos deja de ofrecerse al aplicar cambios."""
    config = _obtener_o_crear(db)
    nombre_anterior = config.keytab_filename
    config.keytab_data = None
    config.keytab_filename = None
    config.keytab_uploaded_at = None
    db.add(AuditLog(
        admin_id=current_admin.id, admin_username=current_admin.username,
        action="delete", entity="kerberos_keytab", entity_id=config.id,
        old_value=f"keytab: {nombre_anterior}",
    ))
    db.commit()
    mark_dirty()
    return {"status": "ok"}
