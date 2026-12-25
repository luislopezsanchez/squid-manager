"""Rutas de backup, restore e importación de squid.conf."""

import json
import logging
import re
from io import StringIO

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File, Form
from fastapi.responses import StreamingResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, defer

from app.database import get_db
from app.models.admin import Admin
from app.models.acl import Acl
from app.models.access_rule import AccessRule
from app.models.proxy_user import ProxyUser
from app.models.squid_settings import SquidSetting
from app.models.delay_pool import DelayPool
from app.models.navigation_quota import NavigationQuota
from app.models.ldap_config import LdapConfig
from app.models.ldap_user import LdapUser
from app.models.monitored_node import MonitoredNode
from app.models.user_group import UserGroup, UserGroupMember
from app.models.audit_log import AuditLog
from app.services.auth_service import require_writer, require_superadmin
from app.services.config_state import mark_dirty
from app.services.squid_names import (
    validate_name, validate_acl_type, validate_value, validate_acl_names,
    known_acl_names, validate_acl_value, validate_member_username, validate_setting_value,
)
from app.i18n import idioma_de_cabecera, traducir_dinamico
from app.utils import utcnow

logger = logging.getLogger(__name__)
router = APIRouter()

_USERNAME = re.compile(r"^[A-Za-z0-9._][A-Za-z0-9._-]{0,63}$")  # mismo patrón que proxy_users.USERNAME_PATTERN
_FORBIDDEN_URL = re.compile(r"[\s\x00-\x1f]")

BACKUP_VERSION = "0.6.0"
# Un backup de esta herramienta son unos pocos cientos de KB. El límite evita
# que una subida grande se lea entera en memoria.
MAX_UPLOAD_BYTES = 8 * 1024 * 1024


async def _read_upload(file: UploadFile, limite: int = MAX_UPLOAD_BYTES) -> bytes:
    """Lee el fichero subido aplicando un límite de tamaño."""
    chunks = []
    total = 0
    while True:
        chunk = await file.read(64 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > limite:
            raise HTTPException(
                413,
                detail=f"El archivo supera el límite de {limite // (1024 * 1024)} MB",
            )
        chunks.append(chunk)
    return b"".join(chunks)


# ============================================
# BACKUP - Exportar toda la configuración a JSON
# ============================================

def build_backup_dict(db: Session, exported_by: str) -> dict:
    """Arma el dict completo de backup -reusado por GET /export (que lo
    sirve como descarga) y por la sincronización de configuración entre
    nodos (central_monitor_service.py), que lo manda directo por HTTP a
    otra instancia en vez de pasar por un archivo intermedio."""
    # Una sola consulta de miembros, agrupada en memoria por group_id, en vez
    # de una consulta por grupo (auditoria 2026-09-09, hallazgo 09-002 -mismo
    # patron en user_groups.py).
    miembros_por_grupo: dict[int, list[str]] = {}
    for m in db.query(UserGroupMember).order_by(UserGroupMember.username).all():
        miembros_por_grupo.setdefault(m.group_id, []).append(m.username)

    backup = {
        "metadata": {
            "platform": "SquidManager",
            "version": BACKUP_VERSION,
            "exported_at": utcnow().isoformat(),
            "exported_by": exported_by,
        },
        "squid_settings": [
            {"key": s.key, "value": s.value, "category": s.category, "description": s.description}
            for s in db.query(SquidSetting).all()
        ],
        # Una ACL 'file' (carga masiva de dominios) puede tener millones de
        # líneas: incluir su contenido en el backup volvería a convertir un
        # export de "unos pocos cientos de KB" en uno de cientos de MB -lo
        # mismo que la migración 0023 evitó en la propia BD. Se exporta
        # `source`/`line_count` para que quien restaure sepa qué faltó; el
        # contenido real se vuelve a cargar con "Cargar dominios" después de
        # restaurar (ver el aviso que arma restore_backup más abajo).
        "acls": [
            {
                "name": a.name, "type": a.type,
                "value": None if a.source == "file" else a.value,
                "source": a.source, "line_count": a.line_count,
                "is_category": a.is_category,
                "description": a.description, "enabled": a.enabled,
            }
            for a in db.query(Acl).options(defer(Acl.value)).order_by(Acl.id).all()
        ],
        "access_rules": [
            {"action": r.action, "acl_names": r.acl_names, "order": r.order,
             "description": r.description, "enabled": r.enabled}
            for r in db.query(AccessRule).order_by(AccessRule.order, AccessRule.id).all()
        ],
        "proxy_users": [
            {"username": u.username, "enabled": u.enabled,
             "expires_at": u.expires_at.isoformat() if u.expires_at else None}
            for u in db.query(ProxyUser).all()
        ],
        "navigation_quotas": [
            # La cuota es configuración y se preserva; cuánto lleva
            # consumido y si ya se le aplicó la acción son estado de
            # tiempo de ejecución -no tiene sentido resucitar "ya se le
            # había cortado la navegación" desde una foto vieja de la BD.
            {"username": q.username, "quota_bytes": q.quota_bytes, "quota_period": q.quota_period,
             "quota_action": q.quota_action, "quota_throttle_bytes_per_sec": q.quota_throttle_bytes_per_sec}
            for q in db.query(NavigationQuota).all()
        ],
        "delay_pools": [
            {"pool_class": dp.pool_class, "parameters": dp.parameters,
             "acl_name": dp.acl_name, "description": dp.description, "enabled": dp.enabled,
             "targets": dp.targets, "acl_names": dp.acl_names, "download_bps": dp.download_bps,
             "shared": bool(dp.shared)}
            # Los que gestiona solo quota_service.py (quota_id) se excluyen:
            # apuntan a una cuota por id, que al restaurar nace con un id
            # distinto -y si la cuota se vuelve a agotar, el propio hilo de
            # fondo los recrea solo, sin que hagan falta en el backup.
            for dp in db.query(DelayPool).filter(DelayPool.quota_id.is_(None)).all()
        ],
        "user_groups": [
            {
                "name": g.name,
                "description": g.description,
                "members": miembros_por_grupo.get(g.id, []),
            }
            for g in db.query(UserGroup).order_by(UserGroup.name).all()
        ],
        "ldap_users": [
            {"username": u.username, "display_name": u.display_name,
             "email": u.email, "enabled": u.enabled}
            for u in db.query(LdapUser).order_by(LdapUser.username).all()
        ],
        "ldap_config": None,
        # Igual que con la contraseña de bind de LDAP: la contraseña de cada
        # nodo no viaja en el backup, es una credencial contra OTRO sistema
        # (otra instancia de SquidManager), no algo propio de esta.
        "monitored_nodes": [
            {"name": n.name, "url": n.url, "username": n.username, "enabled": n.enabled}
            for n in db.query(MonitoredNode).order_by(MonitoredNode.name).all()
        ],
    }

    ldap = db.query(LdapConfig).first()
    if ldap:
        # La contraseña de bind no se exporta a propósito.
        backup["ldap_config"] = {
            "server_url": ldap.server_url, "bind_dn": ldap.bind_dn,
            "search_base": ldap.search_base, "user_filter": ldap.user_filter,
            "enabled": ldap.enabled,
        }

    return backup


@router.get("/export")
def export_backup(
    db: Session = Depends(get_db),
    admin: Admin = Depends(require_writer),
):
    """Exportar toda la configuración de SquidManager a un archivo JSON.

    Incluye grupos, miembros y allow-list de LDAP: sin ellos, restaurar dejaba
    reglas apuntando a grupos inexistentes y la configuración no era válida.
    """
    backup = build_backup_dict(db, admin.username)
    json_str = json.dumps(backup, indent=2, ensure_ascii=False)
    filename = f"squidmanager-backup-{utcnow().strftime('%Y%m%d-%H%M%S')}.json"

    return StreamingResponse(
        StringIO(json_str),
        media_type="application/json",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )


# ============================================
# RESTORE - Importar backup JSON
# ============================================

@router.post("/restore")
async def restore_backup(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    admin: Admin = Depends(require_superadmin),
):
    """Restaurar configuración desde un archivo JSON de backup de SquidManager (formato heredado, OBSOLETO: se mantiene para
    poder restaurar copias antiguas; las nuevas deben hacerse con el formato v2 `/export-v2` y `/restore-v2`)."""
    content = await _read_upload(file)
    try:
        backup = json.loads(content.decode("utf-8"))
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Archivo JSON inválido")
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Error leyendo archivo: {e}")

    if "metadata" not in backup or "platform" not in backup["metadata"]:
        raise HTTPException(status_code=400, detail="No es un backup válido de SquidManager")

    try:
        return _aplicar_backup_heredado(db, backup, admin)
    except (KeyError, TypeError, AttributeError, ValueError) as e:
        # Un archivo con campos que faltan o de otro tipo no es un error del servidor: se deshace lo hecho y se explica.
        db.rollback()
        raise HTTPException(status_code=400, detail=f"Backup mal formado ({type(e).__name__}: {e}). No se restauró nada.")


def _aplicar_backup_heredado(db, backup: dict, admin):
    """Aplica un backup JSON del formato heredado (v1). Obsoleto: usa «Exportar/Restaurar (.smbackup)» (v2)."""
    results = {
        "settings": 0, "acls": 0, "rules": 0, "users": 0,
        "delay_pools": 0, "groups": 0, "ldap_users": 0, "ldap": False,
        "warnings": [],
    }

    # Mismas reglas que en PUT /settings, y por el mismo motivo: sin esto, un
    # backup manipulado inserta una directiva arbitraria en squid.conf (para el
    # resto de claves) o fija trusted_sources/dns_nameservers/auth_exempt_domains
    # a algo peligroso (por ejemplo 0.0.0.0/0 o "*", que eximiria de
    # autenticarse a cualquiera) sin pasar por sus validadores semanticos.
    # ssl_bump_exclude no necesita validacion propia: config_generator ya la
    # trocea por lineas antes de usarla y un dominio de mas ahi no compromete
    # nada (solo decide si SE descifra o no, no si se exige autenticacion).
    from app.services.dns_service import parsear_lista as parsear_dns, validar_servidores
    from app.services.origenes_service import parsear_lista as parsear_origenes, validar_origenes
    from app.services.auth_exempt_service import parsear_lista as parsear_exentos, validar_dominios

    for s in backup.get("squid_settings", []):
        key = s.get("key")
        # Normalizado ANTES de las ramas de abajo: si el backup no traia la
        # clave "value" en absoluto, sin esto el acceso a s["value"] mas abajo
        # (aqui o en el SquidSetting(**s) del else) reventaria con KeyError.
        s["value"] = s.get("value") or ""
        if key == "dns_nameservers":
            valido, mensaje = validar_servidores(parsear_dns(s.get("value")))
            if not valido:
                raise HTTPException(400, detail=mensaje)
        elif key == "trusted_sources":
            valido, mensaje = validar_origenes(parsear_origenes(s.get("value")))
            if not valido:
                raise HTTPException(400, detail=mensaje)
        elif key == "auth_exempt_domains":
            valido, mensaje = validar_dominios(parsear_exentos(s.get("value")))
            if not valido:
                raise HTTPException(400, detail=mensaje)
        elif key != "ssl_bump_exclude" and s["value"]:
            # Solo se valida un valor NO vacio: uno vacio no puede inyectar
            # nada en squid.conf (no hay contenido que interpretar), asi que
            # rechazarlo aqui solo servia para abortar la restauracion entera
            # de un backup viejo o legitimo que alguna vez guardo un ajuste
            # en blanco, antes de que esta validacion existiera en el PUT.
            s["value"] = validate_setting_value(key, s["value"], field=f"valor de «{key}»")
        existing = db.query(SquidSetting).filter(SquidSetting.key == s["key"]).first()
        if existing:
            existing.value = s["value"]
        else:
            db.add(SquidSetting(key=s["key"], value=s["value"]))
        results["settings"] += 1

    for a in backup.get("acls", []):
        a["name"] = validate_name(a["name"], "ACL")
        a["type"] = validate_acl_type(a["type"])
        # Un backup hecho después de la migración 0023 no trae el contenido
        # de una ACL 'file' (ver el export más arriba): se recrea la fila
        # como 'file' sin dominios, y hay que volver a cargarlos a mano.
        # Un backup viejo (de antes de 0023) no tiene "source" en absoluto:
        # se trata como 'inline', igual que se comportaba siempre.
        if a.get("source") == "file":
            existing = db.query(Acl).filter(Acl.name == a["name"]).first()
            if existing:
                existing.type = a["type"]
                existing.description = a.get("description")
                existing.enabled = a["enabled"]
                existing.is_category = a.get("is_category", False)
                if existing.source != "file":
                    existing.source = "file"
                    existing.value = None
                    existing.content_hash = None
                    existing.line_count = a.get("line_count")
            else:
                db.add(Acl(
                    name=a["name"], type=a["type"], value=None, source="file",
                    line_count=a.get("line_count"), is_category=a.get("is_category", False),
                    description=a.get("description"), enabled=a["enabled"],
                ))
            results["warnings"].append(
                f"«{a['name']}» es una ACL de archivo: el backup no incluye sus dominios "
                f"({a.get('line_count') or 0} antes del backup). Volvé a cargarlos en "
                "«Cargar dominios» con el mismo nombre."
            )
        else:
            a["value"] = validate_acl_value(a["value"])
            existing = db.query(Acl).filter(Acl.name == a["name"]).first()
            if existing:
                existing.type = a["type"]
                existing.value = a["value"]
                existing.source = "inline"
                existing.description = a.get("description")
                existing.enabled = a["enabled"]
                existing.is_category = a.get("is_category", False)
            else:
                db.add(Acl(name=a["name"], type=a["type"], value=a["value"], source="inline",
                           is_category=a.get("is_category", False),
                           description=a.get("description"), enabled=a["enabled"]))
        results["acls"] += 1

    # Sin este flush, una ACL nueva (recien anadida arriba con db.add(), sin
    # id ni fila en la BD todavia porque SessionLocal usa autoflush=False)
    # es invisible para la consulta fresca de known_acl_names() de mas abajo:
    # un backup legitimo con ACLs y reglas nuevas pero SIN grupos (el unico
    # otro sitio que hace flush) se rechazaba entero con "ACL que no existe".
    db.flush()

    # Grupos y miembros: se restauran ANTES que las reglas, porque las reglas
    # los referencian por nombre.
    for g in backup.get("user_groups", []):
        g["name"] = validate_name(g["name"], "grupo")
        group = db.query(UserGroup).filter(UserGroup.name == g["name"]).first()
        if not group:
            group = UserGroup(name=g["name"], description=g.get("description"))
            db.add(group)
            db.flush()
        else:
            group.description = g.get("description")
            db.query(UserGroupMember).filter(UserGroupMember.group_id == group.id).delete()
        for username in g.get("members", []):
            db.add(UserGroupMember(group_id=group.id, username=validate_member_username(username, "miembro de grupo")))
        results["groups"] += 1

    if backup.get("access_rules"):
        # Se recalcula después de restaurar ACLs y grupos: son quienes definen
        # qué nombres son válidos en una regla.
        nombres_validos = known_acl_names(db)
        db.query(AccessRule).delete()
        for r in backup["access_rules"]:
            if r["action"] not in ("allow", "deny"):
                raise HTTPException(400, detail=f"Acción de regla inválida: '{r['action']}'")
            r["acl_names"] = validate_acl_names(r["acl_names"], nombres_validos)
            db.add(AccessRule(
                action=r["action"], acl_names=r["acl_names"],
                order=r["order"], description=r.get("description"),
                enabled=r["enabled"],
            ))
        results["rules"] = len(backup["access_rules"])

    # Los usuarios se recrean sin contraseña: los hashes no se exportan. Se
    # dejan deshabilitados para que quede claro que hay que asignarles una,
    # en lugar de aparecer activos y no poder autenticarse nunca.
    pending_password = []
    for u in backup.get("proxy_users", []):
        if not _USERNAME.match(u["username"]):  # sin la clave o de otro tipo: «mal formado» (KeyError/TypeError)
            raise HTTPException(400, detail=f"Usuario no válido en el backup: «{str(u.get('username'))[:64]}».")
        existing = db.query(ProxyUser).filter(ProxyUser.username == u["username"]).first()
        if not existing:
            db.add(ProxyUser(
                username=u["username"],
                password_hash="",
                htpasswd_hash=None,
                enabled=False,
                expires_at=None,
            ))
            pending_password.append(u["username"])
            results["users"] += 1
        else:
            existing.enabled = u["enabled"]

    if pending_password:
        results["warnings"].append(
            "Estos usuarios se han creado sin contraseña y están deshabilitados; "
            "asígnales una con «Resetear contraseña»: " + ", ".join(pending_password)
        )

    for q in backup.get("navigation_quotas", []):
        q["username"] = validate_member_username(q["username"], "usuario de la cuota")
        existing = db.query(NavigationQuota).filter(NavigationQuota.username == q["username"]).first()
        if not existing:
            db.add(NavigationQuota(
                username=q["username"],
                quota_bytes=q["quota_bytes"],
                quota_period=q.get("quota_period"),
                quota_action=q.get("quota_action") or "cut",
                quota_throttle_bytes_per_sec=q.get("quota_throttle_bytes_per_sec"),
                quota_period_started_at=utcnow(),
            ))
        else:
            existing.quota_bytes = q["quota_bytes"]
            existing.quota_period = q.get("quota_period")
            existing.quota_action = q.get("quota_action") or "cut"
            existing.quota_throttle_bytes_per_sec = q.get("quota_throttle_bytes_per_sec")

    for lu in backup.get("ldap_users", []):
        lu["username"] = validate_member_username(lu["username"], "usuario LDAP")
        existing = db.query(LdapUser).filter(LdapUser.username == lu["username"]).first()
        if existing:
            existing.display_name = lu.get("display_name")
            existing.email = lu.get("email")
            existing.enabled = lu.get("enabled", False)
        else:
            db.add(LdapUser(
                username=lu["username"], display_name=lu.get("display_name"),
                email=lu.get("email"), enabled=lu.get("enabled", False),
            ))
        results["ldap_users"] += 1

    if backup.get("delay_pools"):
        nombres_validos = known_acl_names(db)
        db.query(DelayPool).delete()
        for dp in backup["delay_pools"]:
            dp["parameters"] = validate_value(dp["parameters"], field="parámetros del delay pool")
            if dp.get("acl_name"):
                dp["acl_name"] = validate_acl_names(dp["acl_name"], nombres_validos)
            if dp.get("acl_names"):
                dp["acl_names"] = validate_acl_names(dp["acl_names"], nombres_validos)
            dp = {k: v for k, v in dp.items() if k in {
                "pool_class", "parameters", "acl_name", "description", "enabled",
                "targets", "acl_names", "download_bps", "shared"}}
            db.add(DelayPool(**dp))
        results["delay_pools"] = len(backup["delay_pools"])

    ldap_data = backup.get("ldap_config")
    if ldap_data:
        # Lista cerrada de campos (nada de **ldap_data) y mismas barreras que PUT /ldap: los
        # valores acaban en ldap_helper.conf, donde un salto de línea inyectaría otra opción.
        campos_ldap = ("server_url", "bind_dn", "search_base", "user_filter", "enabled")
        try:
            ldap_data = {
                k: (validate_value(ldap_data[k], field=f"«{k}» de LDAP") if isinstance(ldap_data.get(k), str) else ldap_data.get(k))
                for k in campos_ldap if k in ldap_data
            }
        except KeyError:
            raise HTTPException(400, detail="La configuración LDAP del backup está incompleta.")
        if not all(k in ldap_data for k in campos_ldap):
            raise HTTPException(400, detail="La configuración LDAP del backup está incompleta.")
        existing = db.query(LdapConfig).first()
        if existing:
            existing.server_url = ldap_data["server_url"]
            existing.bind_dn = ldap_data["bind_dn"]
            existing.search_base = ldap_data["search_base"]
            existing.user_filter = ldap_data["user_filter"]
            existing.enabled = ldap_data["enabled"]
        else:
            db.add(LdapConfig(bind_password="", **ldap_data))
            results["warnings"].append(
                "La contraseña de bind de LDAP no viaja en los backups: vuelve a "
                "introducirla en Configuración LDAP."
            )
        results["ldap"] = True

    nodos_sin_password = []
    for nodo_data in backup.get("monitored_nodes", []):
        if not str(nodo_data.get("url", "")).startswith(("http://", "https://")) or _FORBIDDEN_URL.search(nodo_data["url"]):
            raise HTTPException(400, detail="URL de nodo no válida en el backup.")
        existing = db.query(MonitoredNode).filter(MonitoredNode.url == nodo_data["url"]).first()
        if existing:
            existing.name = nodo_data["name"]
            existing.username = nodo_data["username"]
            existing.enabled = nodo_data["enabled"]
        else:
            db.add(MonitoredNode(
                name=nodo_data["name"], url=nodo_data["url"], username=nodo_data["username"],
                password="", enabled=False,
            ))
            nodos_sin_password.append(nodo_data["name"])
    if nodos_sin_password:
        results["warnings"].append(
            "Las contraseñas de los nodos de monitoreo centralizado no viajan en los "
            "backups: se crearon deshabilitados, vuelve a introducirles la contraseña "
            "y habilítalos -" + ", ".join(nodos_sin_password) + "."
        )
    if backup.get("monitored_nodes"):
        results["monitored_nodes"] = len(backup["monitored_nodes"])

    db.add(AuditLog(
        admin_id=admin.id, admin_username=admin.username,
        action="restore", entity="backup",
        new_value=f"backup de {backup['metadata'].get('exported_at', 'fecha desconocida')}",
    ))
    db.commit()
    # La configuración de Squid en disco sigue siendo la anterior hasta que se
    # pulse «Aplicar cambios».
    mark_dirty()

    results["warnings"].append("Revisa la configuración y pulsa «Aplicar cambios» para activarla.")
    return {"status": "ok", "message": "Backup restaurado correctamente", "details": results}


# ============================================
# BACKUP FORMATO 2 (.smbackup): exportar / restaurar idéntico
# ============================================
from app.services import backup_v2_service as b2  # noqa: E402 - import diferido a propósito


class ExportRequest(BaseModel):
    contrasena: str | None = Field(None, max_length=200,
                                   description="Si se indica, el backup incluye los secretos (hashes de contraseñas de usuarios, "
                                               "claves de LDAP/SMTP/Telegram/IA) cifrados con esta contraseña.")
    incluir_listas: bool = True


@router.post("/export-v2")
def export_backup_v2(
    data: ExportRequest,
    db: Session = Depends(get_db),
    admin: Admin = Depends(require_superadmin),
):
    """Crea un backup `.smbackup` completo de la configuración. Con `contrasena`
    incluye también las credenciales (cifradas); sin ella, ningún secreto."""
    from app.config import settings as app_settings

    if data.contrasena is not None and len(data.contrasena) < 8:
        raise HTTPException(400, detail="La contraseña del backup debe tener al menos 8 caracteres.")
    contenido = b2.exportar(db, admin.username, app_settings.APP_VERSION,
                            passphrase=data.contrasena or None, incluir_listas=data.incluir_listas)
    db.add(AuditLog(admin_id=admin.id, admin_username=admin.username, action="export", entity="backup",
                    new_value=f"backup v2 ({'con' if data.contrasena else 'sin'} secretos, {len(contenido) // 1024} KB)"))
    db.commit()
    nombre = f"squidmanager-{utcnow().strftime('%Y%m%d-%H%M%S')}.smbackup"
    return Response(contenido, media_type="application/octet-stream",
                    headers={"Content-Disposition": f"attachment; filename={nombre}"})


@router.post("/restore-v2")
async def restore_backup_v2(
    request: Request,
    file: UploadFile = File(...),
    contrasena: str | None = Form(None),
    modo: str = Form("combinar"),
    simular: bool = Form(True),
    aplicar: bool = Form(False),
    db: Session = Depends(get_db),
    admin: Admin = Depends(require_superadmin),
):
    """Restaura un `.smbackup`. `simular=true` (por defecto) valida todo y devuelve
    el informe de lo que pasaría SIN tocar nada; con `simular=false` lo aplica,
    todo o nada. `modo`: «combinar» (agrega y actualiza) o «reemplazar» (deja el
    servidor igual al backup, eliminando lo que no esté en él)."""
    # Un .smbackup con listas de dominios grandes pesa decenas de MB (nginx admite hasta 250).
    datos = await _read_upload(file, limite=250 * 1024 * 1024)
    try:
        paquete = b2.leer_paquete(datos, contrasena or None)
        resumen = b2.inspeccionar(paquete)
        if paquete.requiere_passphrase and simular:
            # Se puede revisar el contenido sin la contraseña, pero se avisa de lo que falta.
            resumen["aviso_contrasena"] = "Este backup incluye credenciales cifradas: pide la contraseña para restaurarlas."
        informe = b2.restaurar(db, paquete, modo=modo, simular=simular,
                               restaurar_modulos=admin.role == "superadmin")
    except b2.BackupError as e:
        raise HTTPException(400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Restauración de backup v2 fallida")
        raise HTTPException(400, detail=f"No se pudo restaurar el backup: {e}")

    salida = {"status": "ok", "backup": resumen, **informe.como_dict()}
    if not simular:
        _despues_de_restaurar(db, admin, aplicar, salida)
    idioma = idioma_de_cabecera(request.headers.get("accept-language"))
    salida["avisos"] = [traducir_dinamico(a, idioma) for a in salida.get("avisos", [])]
    if resumen.get("aviso_contrasena"):
        resumen["aviso_contrasena"] = traducir_dinamico(resumen["aviso_contrasena"], idioma)
    return salida


def _despues_de_restaurar(db: Session, admin: Admin, aplicar: bool, salida: dict) -> None:
    """Deja los archivos auxiliares coherentes con la base recién restaurada y, si se
    pidió, aplica la configuración a Squid."""
    from app.models.ldap_config import LdapConfig
    from app.services.squid_service import (
        apply_squid_config, purge_credentials, realm_actual, write_digest_file, write_ldap_aux_files, write_passwd_file,
    )

    try:
        write_passwd_file(db)
        write_digest_file(db, realm_actual(db))
        ldap = db.query(LdapConfig).first()
        if ldap:
            write_ldap_aux_files(ldap, [u.username for u in db.query(LdapUser).filter(LdapUser.enabled == True).all()])  # noqa: E712
    except Exception as e:
        salida.setdefault("avisos", []).append(f"No se pudieron escribir algunos archivos auxiliares: {e}")
    db.add(AuditLog(admin_id=admin.id, admin_username=admin.username, action="restore", entity="backup",
                    new_value=f"backup v2 restaurado ({salida.get('modo')})"))
    db.commit()
    mark_dirty()
    if aplicar:
        resultado = apply_squid_config(db)
        salida["aplicado"] = {"status": resultado.get("status"), "message": resultado.get("message")}
        if resultado.get("status") != "ok":
            # Los datos sí quedaron restaurados, pero Squid sigue con la configuración anterior: no es un éxito
            # (auditoría 2026-12-24, FUN-1).
            salida["status"] = "parcial"
            salida.setdefault("avisos", []).append(
                f"Los datos se restauraron, pero aplicarlos a Squid falló: {resultado.get('message')}. "
                "Corrige el problema y pulsa «Aplicar cambios».")
        else:
            salida.setdefault("avisos", []).append("La configuración restaurada ya se aplicó a Squid.")
    else:
        salida.setdefault("avisos", []).append(
            "La configuración restaurada está pendiente: pulsa «Aplicar cambios» para activarla.")
    try:
        purge_credentials()
    except Exception as e:
        logger.warning("No se pudo vaciar la caché de credenciales tras restaurar: %s", e)


# ============================================
# IMPORTAR squid.conf tradicional (analizar -> revisar -> aplicar)
# ============================================
#
# Un Squid administrado a mano varía demasiado de una instalación a otra
# (include de ACLs en archivos aparte, NTLM/AD, squidGuard, proxy padres con
# opciones propias...) como para que un import de un solo paso sea seguro:
# la versión anterior escribía en la BD directo al subir el archivo, sin
# soporte de `include` (con lo que un squid.conf típico, que separa ACLs y
# reglas en archivos incluidos, importaba "0 ACLs, 0 reglas" sin que nadie
# se enterara de por qué) y sin validar nombres/tipos contra lo que el resto
# del panel exige. Ahora es un análisis (nada se escribe) seguido de una
# aplicación explícita sobre lo ya revisado -ver squid_import_service.py-.
from app.services import squid_import_service as import_svc  # noqa: E402 - import diferido a propósito

MAX_IMPORT_FILES = 60
MAX_ARCHIVO_COMPRIMIDO_MIEMBROS = 400
MAX_TEXTO_POR_ARCHIVO = 6 * 1024 * 1024
MAX_TEXTO_TOTAL = 40 * 1024 * 1024


def _extraer_con_bsdtar(nombre: str, datos: bytes):
    """Lee un .rar / .7z / .tar.xz / .tar.bz2 con `bsdtar` (libarchive, licencia libre:
    a diferencia de `unrar` no hace falta nada propietario). Se extrae a un directorio
    temporal con límites de cantidad, tamaño por archivo y tiempo; solo se devuelven
    archivos regulares (los enlaces simbólicos se ignoran) y el directorio se borra siempre."""
    import os
    import resource
    import shutil
    import subprocess
    import tempfile

    if not shutil.which("bsdtar"):
        raise HTTPException(
            400,
            detail="Este servidor no puede leer archivos .rar / .7z (falta el paquete libarchive-tools). "
                   "Instálalo, o sube un .zip / .tar.gz.",
        )
    tmp = tempfile.mkdtemp(prefix="sm-import-")
    try:
        ruta_arch = os.path.join(tmp, "entrada" + os.path.splitext(nombre)[1].lower())
        with open(ruta_arch, "wb") as fh:
            fh.write(datos)
        try:
            listado = subprocess.run(["bsdtar", "-tf", ruta_arch], capture_output=True, timeout=30)
        except subprocess.TimeoutExpired:
            raise HTTPException(400, detail=f"«{nombre}» tardó demasiado en abrirse.")
        if listado.returncode != 0:
            raise HTTPException(
                400,
                detail=f"No se pudo leer «{nombre}»: puede estar dañado, protegido con contraseña o ser un formato no compatible.",
            )
        if len(listado.stdout.splitlines()) > MAX_ARCHIVO_COMPRIMIDO_MIEMBROS:
            raise HTTPException(400, detail="El archivo comprimido tiene demasiados archivos.")

        destino = os.path.join(tmp, "contenido")
        os.mkdir(destino)

        def _limites():  # ningún archivo extraído puede pasar de MAX_TEXTO_POR_ARCHIVO * 4
            tope = MAX_TEXTO_POR_ARCHIVO * 4
            resource.setrlimit(resource.RLIMIT_FSIZE, (tope, tope))

        try:
            r = subprocess.run(
                ["bsdtar", "-xf", ruta_arch, "-C", destino, "--no-same-owner", "--no-same-permissions"],
                capture_output=True, timeout=60, preexec_fn=_limites,
            )
        except subprocess.TimeoutExpired:
            raise HTTPException(400, detail=f"«{nombre}» tardó demasiado en descomprimirse.")
        if r.returncode != 0:
            raise HTTPException(400, detail=f"No se pudo descomprimir «{nombre}»: puede estar dañado o protegido con contraseña.")

        salida = []
        for raiz, _dirs, archivos in os.walk(destino, followlinks=False):
            for a in archivos:
                p = os.path.join(raiz, a)
                if os.path.islink(p) or not os.path.isfile(p) or os.path.getsize(p) > MAX_TEXTO_POR_ARCHIVO:
                    continue
                with open(p, "rb") as fh:
                    salida.append((os.path.relpath(p, destino), fh.read()))
        return salida
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _expandir_subidas(subidas: list[tuple[str, bytes]]) -> dict[str, str]:
    """Convierte lo subido en {nombre: texto}. Acepta los archivos sueltos y
    también un .zip / .tar / .tar.gz / .tgz / .rar / .7z con todo el directorio del Squid de
    origen (lo habitual al migrar: se comprime /etc/squid y se sube). Solo se
    leen archivos de texto; carpetas, enlaces y binarios se ignoran, con
    límites de cantidad y tamaño."""
    import io
    import tarfile
    import zipfile

    contenidos: dict[str, tuple[str, int]] = {}  # basename -> (texto, profundidad de ruta)
    total = 0

    def _agregar(ruta: str, datos: bytes):
        nonlocal total
        if not datos or len(datos) > MAX_TEXTO_POR_ARCHIVO or b"\x00" in datos[:4096]:
            return
        total += len(datos)
        if total > MAX_TEXTO_TOTAL:
            raise HTTPException(413, detail="Lo subido supera el tamaño máximo para analizar.")
        ruta = ruta.replace("\\", "/")
        nombre = ruta.split("/")[-1]
        if not nombre:
            return
        profundidad = ruta.count("/")
        previo = contenidos.get(nombre)
        if previo is None or profundidad < previo[1]:
            contenidos[nombre] = (datos.decode("utf-8", errors="replace"), profundidad)

    for nombre, datos in subidas:
        bajo = nombre.lower()
        try:
            if bajo.endswith(".zip"):
                with zipfile.ZipFile(io.BytesIO(datos)) as z:
                    miembros = [i for i in z.infolist() if not i.is_dir()]
                    if len(miembros) > MAX_ARCHIVO_COMPRIMIDO_MIEMBROS:
                        raise HTTPException(400, detail="El .zip tiene demasiados archivos.")
                    for i in miembros:
                        if i.file_size <= MAX_TEXTO_POR_ARCHIVO:
                            _agregar(i.filename, z.read(i))
            elif bajo.endswith((".tar", ".tar.gz", ".tgz")):
                with tarfile.open(fileobj=io.BytesIO(datos), mode="r:*") as t:
                    miembros = [m for m in t.getmembers() if m.isfile()]
                    if len(miembros) > MAX_ARCHIVO_COMPRIMIDO_MIEMBROS:
                        raise HTTPException(400, detail="El archivo comprimido tiene demasiados archivos.")
                    for m in miembros:
                        if m.size <= MAX_TEXTO_POR_ARCHIVO:
                            f = t.extractfile(m)
                            if f:
                                _agregar(m.name, f.read())
            elif bajo.endswith((".rar", ".7z", ".tar.xz", ".tar.bz2", ".tbz2")):
                for ruta, contenido in _extraer_con_bsdtar(nombre, datos):
                    _agregar(ruta, contenido)
            else:
                _agregar(nombre, datos)
        except (zipfile.BadZipFile, tarfile.TarError) as e:
            raise HTTPException(400, detail=f"No se pudo leer «{nombre}»: {e}")
    return {n: t for n, (t, _) in contenidos.items()}


@router.post("/analyze-squid-conf")
async def analyze_squid_conf(
    request: Request,
    files: list[UploadFile] = File(...),
    principal: str | None = Form(None),
    db: Session = Depends(get_db),
    admin: Admin = Depends(require_superadmin),
):
    """Analiza un Squid tradicional SIN escribir nada en la base de datos.

    Se suben el squid.conf y, si los hay, los archivos que lo acompañan
    (listas de ACL, usuarios htpasswd/htdigest) -sueltos o dentro de un .zip /
    .tar.gz-. Las rutas del servidor de origen (`/etc/squid/lista`) se
    resuelven por el NOMBRE del archivo. `principal` es el squid.conf; si no
    se indica se busca el archivo llamado squid.conf.

    Devuelve un informe detallado (qué se importaría, qué no y por qué) más
    un token de corta duración para confirmar con /apply-squid-import sin
    tener que volver a subir los archivos.
    """
    if len(files) > MAX_IMPORT_FILES:
        raise HTTPException(400, detail=f"Como mucho {MAX_IMPORT_FILES} archivos por vez (o sube un .zip / .tar.gz).")

    subidas = [(f.filename or "squid.conf", await _read_upload(f)) for f in files]
    contenidos = _expandir_subidas(subidas)

    if principal and principal not in contenidos:
        principal = next((n for n in contenidos if n.split("/")[-1] == principal.split("/")[-1]), None)
    if not principal:
        principal = next((n for n in contenidos if n == "squid.conf"), None) or next(
            (n for n in contenidos if n.endswith(".conf") and "squid" in n), None)
    if not principal:
        raise HTTPException(400, detail="No se encontró el squid.conf entre lo subido. Incluye el archivo squid.conf.")

    from app.models.ldap_config import LdapConfig
    existentes = {a[0] for a in db.query(Acl.name).all()}
    conocidos = import_svc.known_acl_names(db)
    usuarios_existentes = {u[0] for u in db.query(ProxyUser.username).all()}
    ldap = db.query(LdapConfig).first()

    resultado = import_svc.analizar(
        contenidos, principal, existentes, conocidos,
        usuarios_existentes=usuarios_existentes, ldap_habilitado=bool(ldap and ldap.enabled),
    )
    token = import_svc.guardar_analisis(resultado)

    idioma = idioma_de_cabecera(request.headers.get("accept-language"))

    def _t(texto):
        return traducir_dinamico(texto, idioma) if texto else texto

    def _acl_dict(a):
        return {"name": a.name, "type": a.type, "value": a.value, "estado": a.estado, "motivo": _t(a.motivo),
                "origen": a.origen, "entradas": len(a.lista) if a.lista is not None else None}

    def _regla_dict(r):
        return {"action": r.action, "acl_names": r.acl_names, "estado": r.estado, "motivo": _t(r.motivo)}

    # Los DNS del Squid de origen pueden no ser alcanzables desde ESTE servidor (otra red):
    # se comprueba aquí para avisar antes de importar, no al pulsar «Aplicar cambios».
    dns_info = None
    dns_setting = next((s for s in resultado.settings if s.key == "dns_nameservers"), None)
    if dns_setting:
        from app.services.dns_service import parsear_lista, validar_servidores, probar_servidores
        servidores = parsear_lista(dns_setting.value)
        if servidores:
            valido, msg = validar_servidores(servidores)
            ok, msg = (probar_servidores(servidores) if valido else (False, msg))
            dns_info = {"servidores": servidores, "alcanzable": bool(ok), "mensaje": msg}

    return {
        "status": "ok",
        "token": token,
        "principal": principal,
        "dns": dns_info,
        "archivos_leidos": sorted(contenidos),
        "resumen": resultado.resumen(),
        "acls": [_acl_dict(a) for a in resultado.acls],
        "reglas": [_regla_dict(r) for r in resultado.reglas],
        "settings": [{"key": s.key, "value": s.value} for s in resultado.settings],
        "usuarios": [
            {"username": u.username, "estado": u.estado, "motivo": _t(u.motivo), "formato": u.hash_formato,
             "digest": bool(u.digest_ha1), "habilitado": u.habilitado}
            for u in resultado.usuarios
        ],
        "esquema_auth": resultado.esquema_auth,
        "realm_auth": resultado.realm_auth,
        "archivos_usuarios": resultado.archivos_usuarios,
        "archivos_lista": resultado.archivos_lista,
        "extra_safe_ports": resultado.extra_safe_ports,
        "extra_ssl_ports": resultado.extra_ssl_ports,
        "never_direct": resultado.never_direct,
        "direct_domains": resultado.direct_domains,
        "notas": [_t(n) for n in resultado.notas],
        "delay_pools": [{"pool_class": d.pool_class, "parameters": d.parameters} for d in resultado.delay_pools],
        "parent_proxy": (
            {
                "host": resultado.parent_proxy.host, "port": resultado.parent_proxy.port,
                "username": resultado.parent_proxy.username, "estado": resultado.parent_proxy.estado,
                "motivo": _t(resultado.parent_proxy.motivo),
            }
            if resultado.parent_proxy else None
        ),
        "no_soportadas": [
            {"directiva": h.directiva, "archivo": h.archivo, "linea": h.linea, "motivo": _t(h.motivo)}
            for h in resultado.no_soportadas
        ],
        "desconocidas": [
            {"directiva": h.directiva, "archivo": h.archivo, "linea": h.linea, "motivo": _t(h.motivo)}
            for h in resultado.desconocidas
        ],
        "includes_faltantes": resultado.includes_faltantes,
    }


@router.post("/apply-squid-import")
def apply_squid_import(
    request: Request,
    token: str = Form(...),
    importar_usuarios: bool = Form(True),
    importar_dns: bool = Form(True),
    db: Session = Depends(get_db),
    admin: Admin = Depends(require_superadmin),
):
    """Aplica un análisis previo (por su token de /analyze-squid-conf).

    El token vive en memoria unos minutos y se consume al usarlo: no se
    puede aplicar el mismo análisis dos veces ni reutilizarlo más tarde.
    """
    resultado = import_svc.recuperar_analisis(token)
    if resultado is None:
        raise HTTPException(
            400,
            detail="El análisis expiró o ya se aplicó. Vuelve a subir el archivo y analízalo de nuevo.",
        )

    if not importar_usuarios:
        resultado.usuarios = []
    if not importar_dns:
        resultado.settings = [x for x in resultado.settings if x.key != "dns_nameservers"]

    detalle = import_svc.aplicar(db, resultado)

    db.add(AuditLog(
        admin_id=admin.id, admin_username=admin.username,
        action="import", entity="squid_conf",
        new_value=(f"{detalle['acls']} ACLs, {detalle['reglas']} reglas, {detalle['settings']} ajustes, "
                   f"{detalle['usuarios']} usuarios"),
    ))
    db.commit()
    mark_dirty()

    detalle["avisos"].append("Revisa la configuración importada y pulsa «Aplicar cambios» para activarla.")
    idioma = idioma_de_cabecera(request.headers.get("accept-language"))
    detalle["avisos"] = [traducir_dinamico(a, idioma) for a in detalle["avisos"]]
    return {"status": "ok", "message": "Importación aplicada", "details": detalle}
