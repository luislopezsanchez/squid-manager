"""Rutas de configuración LDAP/Active Directory."""

import logging
import re
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from datetime import datetime
from pydantic import BaseModel

from app.utils.secretos import MENSAJE, falta_reescribir
from app.database import get_db
from app.models.admin import Admin
from app.models.ldap_config import LdapConfig
from app.models.ldap_user import LdapUser
from app.models.audit_log import AuditLog
from app.services.auth_service import get_current_admin, require_writer
from app.services.squid_service import write_ldap_aux_files, reload_squid, purge_credentials

logger = logging.getLogger(__name__)
router = APIRouter()


def _escapar_filtro_ldap(valor: str) -> str:
    """Escapa un valor para insertarlo en un filtro LDAP (RFC 4515).

    Sin esto, un nombre de usuario con paréntesis o asterisco altera la
    estructura del filtro de búsqueda. Misma lógica que
    squid/auth_helper.py:_escapar_filtro_ldap (el que autentica de verdad
    cada login del proxy) — no se pueden compartir en un único import porque
    ese script corre en el runtime de Squid, fuera del paquete del backend.
    Si se cambia aquí, hay que cambiarla también allí: un test
    (backend/tests/test_ldap_escape_consistente.py) compara ambas copias
    para detectar si alguna vez se desincronizan.
    """
    return (
        valor.replace("\\", "\\5c").replace("*", "\\2a")
        .replace("(", "\\28").replace(")", "\\29").replace("\x00", "\\00")
    )


def _validar_ca(ca_cert: str | None) -> str | None:
    ca = (ca_cert or "").strip()
    if not ca:
        return None
    if len(ca) > 64 * 1024 or "-----BEGIN CERTIFICATE-----" not in ca:
        raise HTTPException(400, detail="La CA del servidor LDAP tiene que ser un certificado en formato PEM.")
    return ca + "\n"


def _servidor(url: str, verify_cert: bool, ca_cert: str | None, timeout: int):
    """Server de ldap3 que verifica el certificado en ldaps:// y StartTLS (revisión externa 2026-12-25). Sin `ca_cert`
    se usan las CA del sistema; el nombre del servidor tiene que coincidir con el del certificado."""
    import ssl
    from ldap3 import Server, Tls

    tls = Tls(validate=ssl.CERT_REQUIRED if verify_cert else ssl.CERT_NONE, ca_certs_data=ca_cert or None)
    return Server(url, connect_timeout=timeout, tls=tls)


class LdapConfigUpdate(BaseModel):
    server_url: str
    bind_dn: str
    bind_password: str
    search_base: str
    user_filter: str = "(uid=%s)"
    sync_filter: str = "(&(objectCategory=person)(objectClass=user))"
    enabled: bool = False
    verify_cert: bool = True
    ca_cert: str | None = None


@router.get("/config")
def get_ldap_config(
    db: Session = Depends(get_db),
    _: Admin = Depends(get_current_admin),
):
    """Obtiene la configuración LDAP actual."""
    config = db.query(LdapConfig).first()
    if not config:
        return {
            "server_url": "",
            "bind_dn": "",
            "bind_password": "",
            "search_base": "",
            "user_filter": "(uid=%s)",
            "sync_filter": "(&(objectCategory=person)(objectClass=user))",
            "enabled": False,
            "verify_cert": True,
            "ca_cert": "",
        }
    return {
        "id": config.id,
        "server_url": config.server_url,
        "bind_dn": config.bind_dn,
        "bind_password": "***" if config.bind_password else "",
        "search_base": config.search_base,
        "user_filter": config.user_filter,
        "sync_filter": config.sync_filter or "(&(objectCategory=person)(objectClass=user))",
        "enabled": config.enabled,
        "verify_cert": config.verify_cert,
        "ca_cert": config.ca_cert or "",
    }


@router.put("/config")
def update_ldap_config(
    data: LdapConfigUpdate,
    db: Session = Depends(get_db),
    current_admin: Admin = Depends(require_writer),
):
    """Actualiza la configuración LDAP."""
    for campo, valor in (("URL del servidor", data.server_url), ("Bind DN", data.bind_dn), ("Base de búsqueda", data.search_base),
                         ("Filtro de usuario", data.user_filter), ("Contraseña de enlace", data.bind_password)):
        if valor and re.search(r"[\r\n\x00]", valor):
            raise HTTPException(400, detail=f"El campo «{campo}» no puede contener saltos de línea.")
    from app.utils import destinos
    destinos.comprobar(data.server_url or "", "servidor LDAP")
    ca_cert = _validar_ca(data.ca_cert)
    # Mismo motivo que en squid_config.py al revés: Digest solo autentica
    # usuarios locales (el helper nunca ve la contraseña en claro, solo el
    # HA1 ya calculado, que no existe para nadie de LDAP). Habilitar LDAP con
    # Digest activo dejaría a esos usuarios sin poder navegar.
    if data.enabled:
        from app.models.squid_settings import SquidSetting

        esquema = db.query(SquidSetting).filter(SquidSetting.key == "proxy_auth_scheme").first()
        if esquema and (esquema.value or "").strip().lower() == "digest":
            raise HTTPException(
                400,
                detail=(
                    "No se puede habilitar LDAP con Digest activo: Digest solo "
                    "autentica usuarios locales del proxy. Cambia el esquema de "
                    "autenticación a Basic en Configuración antes de habilitar LDAP."
                ),
            )

    config = db.query(LdapConfig).first()
    bind_password_cambio = bool(data.bind_password and data.bind_password != "***")  # noqa: S105 - constante sin secreto
    # Dejar de verificar el certificado cuenta como otro destino: la contraseña guardada no viaja sin verificar.
    debilita = bool(config and config.verify_cert and not data.verify_cert)
    if config and falta_reescribir(bool(config.bind_password), bind_password_cambio, (config.server_url, config.bind_dn, False),
                                   (data.server_url, data.bind_dn, debilita)):
        raise HTTPException(400, detail=MENSAJE.format(que="la contraseña de enlace"))
    if config:
        config.server_url = data.server_url
        config.bind_dn = data.bind_dn
        # No sobrescribir la contraseña si viene ***
        if bind_password_cambio:
            config.bind_password = data.bind_password
        config.search_base = data.search_base
        config.user_filter = data.user_filter
        config.sync_filter = data.sync_filter
        config.enabled = data.enabled
        config.verify_cert = data.verify_cert
        config.ca_cert = ca_cert
    else:
        config = LdapConfig(
            id=1,
            server_url=data.server_url,
            bind_dn=data.bind_dn,
            bind_password=data.bind_password if data.bind_password != "***" else "",  # noqa: S105 - constante sin secreto
            search_base=data.search_base,
            user_filter=data.user_filter,
            sync_filter=data.sync_filter,
            enabled=data.enabled,
            verify_cert=data.verify_cert,
            ca_cert=ca_cert,
        )
        db.add(config)
    db.flush()
    # Nunca la bind_password, solo si cambio o no -mismo criterio que el
    # resto de credenciales de terceros del proyecto.
    db.add(AuditLog(
        admin_id=current_admin.id, admin_username=current_admin.username,
        action="update", entity="ldap_config", entity_id=config.id,
        new_value=(
            f"enabled={config.enabled} server_url={config.server_url} bind_dn={config.bind_dn} "
            f"verify_cert={config.verify_cert} "
            f"bind_password={'(cambiada)' if bind_password_cambio else '(sin cambios)'}"
        ),
    ))
    db.commit()

    # Escribir archivos auxiliares (ldap_helper.conf) y recargar Squid
    allowed = [u.username for u in db.query(LdapUser).filter(LdapUser.enabled.is_(True)).all()]
    write_ldap_aux_files(config, allowed)
    reload_squid()

    return {"status": "ok", "message": "Configuración LDAP guardada"}


class LdapTestRequest(BaseModel):
    server_url: str
    bind_dn: str
    bind_password: str
    search_base: str
    user_filter: str = "(uid=%s)"
    verify_cert: bool = True
    ca_cert: str | None = None
    username: str
    password: str


@router.post("/test")
def test_ldap_connection(
    data: LdapTestRequest,
    db: Session = Depends(get_db),
    _: Admin = Depends(require_writer),
):
    """Prueba la conexión LDAP y la autenticación de un usuario usando ldap3.

    Pasos:
      1. Conectar al servidor y hacer bind con la cuenta de servicio (bind_dn).
      2. Buscar el usuario con el filtro configurado (user_filter).
      3. Autenticar como el usuario encontrado (con su contraseña).
    """
    from ldap3 import Connection, SUBTREE

    results = []

    # Si la contraseña de bind viene enmascarada, usar la guardada en BD
    bind_password = data.bind_password
    if bind_password == "***":  # noqa: S105 - constante sin secreto
        saved = db.query(LdapConfig).first()
        # La contraseña guardada solo se reutiliza contra el MISMO servidor y cuenta: si no, quien pueda
        # probar la conexión la enviaría a un servidor propio y la recogería.
        if (saved and (data.server_url or "") == (saved.server_url or "") and (data.bind_dn or "") == (saved.bind_dn or "")
                and (data.verify_cert or not saved.verify_cert)):
            bind_password = saved.bind_password
        else:
            raise HTTPException(400, detail="Para probar otro servidor o cuenta, o sin verificar el certificado, escribe también su contraseña de enlace.")

    # 1. Conectar al servidor
    try:
        from app.utils import destinos
        destinos.comprobar(data.server_url or "", "servidor LDAP")
        server = _servidor(data.server_url, data.verify_cert, _validar_ca(data.ca_cert), 10)
    except Exception as e:
        results.append({"step": "Conexión LDAP", "status": "error",
                        "detail": f"URL de servidor inválida: {e}"})
        return {"results": results, "success": False}

    # 2. Bind con la cuenta de servicio
    try:
        conn = Connection(server, user=data.bind_dn, password=bind_password,
                          auto_bind=True, receive_timeout=10)
    except Exception as e:
        results.append({"step": "Conexión LDAP", "status": "error",
                        "detail": f"Error de conexión o bind: {e}"})
        return {"results": results, "success": False}

    if not conn.bound:
        results.append({"step": "Conexión LDAP", "status": "error",
                        "detail": "Bind fallido: revisa el servidor, bind_dn y la contraseña"})
        return {"results": results, "success": False}

    results.append({"step": "Conexión LDAP", "status": "ok",
                    "detail": "Conexión y bind con la cuenta de servicio exitosos"})

    # 3. Buscar el usuario con el filtro configurado
    safe_username = _escapar_filtro_ldap(data.username)
    search_filter = data.user_filter.replace("%s", safe_username) if "%s" in data.user_filter else data.user_filter
    try:
        conn.search(search_base=data.search_base, search_filter=search_filter,
                    search_scope=SUBTREE, attributes=["cn", "mail", "sAMAccountName", "uid", "userPrincipalName"])
    except Exception as e:
        results.append({"step": "Búsqueda de usuario", "status": "error",
                        "detail": f"Error en la búsqueda: {e}"})
        conn.unbind()
        return {"results": results, "success": False}

    if not conn.entries:
        results.append({"step": "Búsqueda de usuario", "status": "error",
                        "detail": f"Usuario '{data.username}' no encontrado con filtro '{search_filter}' en {data.search_base}"})
        conn.unbind()
        return {"results": results, "success": False}

    user_dn = conn.entries[0].entry_dn
    results.append({"step": "Búsqueda de usuario", "status": "ok",
                    "detail": f"Usuario encontrado: {user_dn}"})

    # 4. Autenticar como el usuario
    try:
        user_conn = Connection(server, user=user_dn, password=data.password,
                               auto_bind=True, receive_timeout=10)
        if user_conn.bound:
            results.append({"step": "Autenticación", "status": "ok",
                            "detail": f"Usuario autenticado correctamente como {user_dn}"})
            user_conn.unbind()
            conn.unbind()
            return {"results": results, "success": True}
        else:
            results.append({"step": "Autenticación", "status": "error",
                            "detail": "Contraseña de usuario incorrecta"})
            conn.unbind()
            return {"results": results, "success": False}
    except Exception as e:
        results.append({"step": "Autenticación", "status": "error",
                        "detail": f"Contraseña incorrecta o error de autenticación: {e}"})
        conn.unbind()
        return {"results": results, "success": False}


def _raiz_dominio(search_base: str) -> str:
    """Extrae la raíz del dominio (los componentes dc=) de un search_base.

    search_base suele estar acotado a donde viven los USUARIOS (p.ej.
    "cn=Users,dc=test,dc=com"), pero los grupos de un Active Directory real
    suelen vivir en otro lado (CN=Builtin, una OU de Grupos aparte, etc.) -
    buscar grupos solo dentro de ese search_base los dejaría afuera. Se
    busca en cambio desde la raíz del dominio (los componentes dc=), en
    todo el subárbol -mismo criterio con el que se inventariaron a mano los
    grupos reales del AD de pruebas al construir esta función.
    """
    partes = [p.strip() for p in search_base.split(",") if p.strip().lower().startswith("dc=")]
    return ",".join(partes) if partes else search_base


@router.get("/groups")
def list_ldap_groups(
    db: Session = Depends(get_db),
    _: Admin = Depends(get_current_admin),
):
    """Busca los grupos existentes en el directorio (para autocompletar).

    Se usa al crear/editar un grupo de LDAP en el panel: sin esto había que
    escribir el nombre exacto del grupo de memoria, sin ninguna
    confirmación de que existe hasta guardar y esperar el primer intento de
    acceso real contra el helper externo.
    """
    config = db.query(LdapConfig).first()
    if not config or not config.enabled:
        raise HTTPException(400, detail="LDAP no está configurado o está deshabilitado")

    from ldap3 import Connection, SUBTREE

    try:
        server = _servidor(config.server_url, config.verify_cert, config.ca_cert, 4)
        conn = Connection(server, user=config.bind_dn, password=config.bind_password,
                          auto_bind=True, receive_timeout=8)
    except Exception as e:
        raise HTTPException(400, detail=f"Error conectando a LDAP: {e}")

    # Paginado por el mismo motivo que la sincronización de usuarios: Active
    # Directory corta a las 1000 entradas (MaxPageSize) sin avisar.
    try:
        entries = conn.extend.standard.paged_search(
            search_base=_raiz_dominio(config.search_base),
            search_filter=(
                "(|(objectClass=group)(objectClass=posixGroup)"
                "(objectClass=groupOfNames)(objectClass=groupOfUniqueNames))"
            ),
            search_scope=SUBTREE,
            attributes=["cn"],
            paged_size=500,
            generator=False,
        )
    except Exception as e:
        conn.unbind()
        raise HTTPException(400, detail=f"Error buscando grupos: {e}")

    nombres = set()
    for entry in entries:
        if entry.get("type") != "searchResEntry":
            continue
        cn = entry.get("attributes", {}).get("cn")
        if isinstance(cn, list):
            cn = cn[0] if cn else None
        if cn:
            nombres.add(cn)

    conn.unbind()
    # Antes se cortaba a 1000 DESPUÉS de leerlos todos: los últimos (por orden alfabético) no se podían elegir y nada lo decía.
    # Se devuelven todos; el tope sólo existe para no mandar una respuesta absurda, y si salta, se avisa.
    ordenados = sorted(nombres)
    return {"groups": ordenados[:MAX_GRUPOS_LDAP], "total": len(ordenados), "truncado": len(ordenados) > MAX_GRUPOS_LDAP}


# ============================================================
# Gestión de usuarios LDAP (allow-list estricto)
# ============================================================

class LdapUserResponse(BaseModel):
    id: int
    username: str
    display_name: str | None
    email: str | None
    enabled: bool
    en_directorio: bool = True
    created_at: datetime | None = None

    class Config:
        from_attributes = True


def _sync_ldap_files(db: Session):
    """Escribe los archivos auxiliares de LDAP y recarga Squid."""
    config = db.query(LdapConfig).first()
    allowed = [u.username for u in db.query(LdapUser).filter(LdapUser.enabled.is_(True)).all()]
    write_ldap_aux_files(config, allowed)
    reload_squid()


MAX_GRUPOS_LDAP = 20000


@router.get("/users", response_model=list[LdapUserResponse])
def list_ldap_users(
    limit: int = Query(1000, ge=1, le=5000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    _: Admin = Depends(get_current_admin),
):
    """Lista los usuarios LDAP sincronizados (allow-list), paginados.

    POST /sync (que puebla esta tabla) se describe como "sincronizacion
    paginada" contra el AD: en un directorio corporativo mediano son miles
    de entradas. limit por defecto en 1000 -generoso, para no romper a los
    consumidores actuales- pero ya no "todos sin tope" (auditoria
    2026-09-09, hallazgo 09-001).
    """
    return (
        db.query(LdapUser).order_by(LdapUser.username)
        .offset(offset).limit(limit).all()
    )


@router.post("/sync")
def sync_ldap_users(
    db: Session = Depends(get_db),
    current_admin: Admin = Depends(require_writer),
):
    """Sincroniza los usuarios desde LDAP/Active Directory.

    - Importa (upsert) todos los usuarios del directorio a la tabla ldap_users.
    - Los usuarios nuevos se crean con enabled=True: pueden navegar apenas se
      sincronizan. Es un modelo deny-list, no allow-list — hay que
      deshabilitar a mano a quien no deba tener acceso.
    - NO almacena contraseñas; solo username, nombre y email.
    """
    config = db.query(LdapConfig).first()
    if not config or not config.enabled:
        raise HTTPException(400, detail="LDAP no está configurado o está deshabilitado")

    from ldap3 import Connection, SUBTREE

    try:
        server = _servidor(config.server_url, config.verify_cert, config.ca_cert, 10)
        conn = Connection(server, user=config.bind_dn, password=config.bind_password,
                          auto_bind=True, receive_timeout=15)
    except Exception as e:
        raise HTTPException(400, detail=f"Error conectando a LDAP: {e}")

    # Búsqueda paginada: Active Directory corta las respuestas en 1000 entradas
    # (MaxPageSize) y devuelve solo la primera página SIN error, así que sin
    # paginar la sincronización parecía correcta y dejaba fuera a la mayoría.
    #
    # El filtro es configurable (sync_filter) porque no es lo mismo para todo
    # tipo de directorio: (objectCategory=person) es exclusivo de Active
    # Directory y contra OpenLDAP/FreeIPA no encuentra a nadie, sin error, solo
    # "0 sincronizados". Se conserva el filtro de AD como valor por defecto.
    filtro = config.sync_filter or "(&(objectCategory=person)(objectClass=user))"
    try:
        entries = conn.extend.standard.paged_search(
            search_base=config.search_base,
            search_filter=filtro,
            search_scope=SUBTREE,
            attributes=["sAMAccountName", "uid", "cn", "mail"],
            paged_size=500,
            generator=False,
        )
    except Exception as e:
        conn.unbind()
        raise HTTPException(400, detail=f"Error buscando usuarios: {e}")

    synced = 0
    # Una sola consulta con los existentes: con decenas de miles de usuarios, una consulta por usuario tardaba minutos.
    # Sin distinguir mayúsculas: el directorio puede devolver «Ana» y la base tener «ana» (el nombre de usuario es único).
    existentes = {u.username.lower(): u for u in db.query(LdapUser).all()}
    vistos: set[int] = set()
    for entry in entries:
        if entry.get("type") != "searchResEntry":
            continue
        attrs = entry.get("attributes", {})

        def _attr(name):
            value = attrs.get(name)  # noqa: B023 - la función se usa dentro de la misma vuelta
            if isinstance(value, list):
                return value[0] if value else None
            return value or None

        # En AD el login es sAMAccountName; en OpenLDAP suele ser uid
        username = _attr("sAMAccountName") or _attr("uid")
        if not username:
            continue
        # Omitir cuentas de máquina (acaban en $) y cuentas del sistema
        if username.endswith("$") or username.lower() in ("krbtgt", "guest", "invitado"):
            continue

        cn = _attr("cn")
        mail = _attr("mail")

        existing = existentes.get(username.lower())
        if existing:
            existing.display_name = cn
            existing.email = mail
            existing.en_directorio = True
            vistos.add(id(existing))
        else:
            # deny-list: nuevos usuarios habilitados por defecto, se
            # deshabilita a mano a quien no deba navegar
            nuevo = LdapUser(username=username, display_name=cn, email=mail, enabled=True, en_directorio=True)
            db.add(nuevo)
            existentes[username.lower()] = nuevo  # un nombre repetido en el directorio no debe insertarse dos veces
            vistos.add(id(nuevo))
        synced += 1

    # Quien ya estaba en la base y el directorio no devolvió: se MARCA (no se borra ni se deshabilita solo).
    # Si el directorio no devolvió a NADIE (filtro o base mal puestos), no se marca a todo el mundo como ausente.
    ausentes = 0
    for u in (existentes.values() if synced else ()):
        if id(u) not in vistos:
            if u.en_directorio:
                u.en_directorio = False
            ausentes += 1

    conn.unbind()
    db.commit()

    _sync_ldap_files(db)

    return {"status": "ok", "synced": synced, "ausentes": ausentes}


@router.post("/users/disable-missing")
def deshabilitar_ausentes(
    db: Session = Depends(get_db),
    current_admin: Admin = Depends(require_writer),
):
    """Deshabilita a los usuarios LDAP que la última sincronización no encontró en el directorio."""
    ausentes = db.query(LdapUser).filter(LdapUser.en_directorio == False, LdapUser.enabled == True).all()  # noqa: E712
    for u in ausentes:
        u.enabled = False
    if ausentes:
        db.add(AuditLog(
            admin_id=current_admin.id, admin_username=current_admin.username,
            action="disable_missing", entity="ldap_user", entity_id=None,
            new_value=f"{len(ausentes)} usuarios: " + ", ".join(u.username for u in ausentes[:20]),
        ))
    db.commit()
    if ausentes:
        _sync_ldap_files(db)
        purge_credentials()
    return {"status": "ok", "deshabilitados": len(ausentes)}


@router.patch("/users/{user_id}/toggle", response_model=LdapUserResponse)
def toggle_ldap_user(
    user_id: int,
    db: Session = Depends(get_db),
    current_admin: Admin = Depends(require_writer),
):
    """Habilita/deshabilita un usuario LDAP para navegar por el proxy."""
    user = db.query(LdapUser).filter(LdapUser.id == user_id).first()
    if not user:
        raise HTTPException(404, detail="Usuario LDAP no encontrado")

    user.enabled = not user.enabled
    db.add(AuditLog(
        admin_id=current_admin.id, admin_username=current_admin.username,
        action="toggle", entity="ldap_user", entity_id=user.id,
        new_value=str(user.enabled),
    ))
    db.commit()

    _sync_ldap_files(db)
    # Quitar a alguien de la allow-list no basta: Squid guarda en caché las
    # credenciales ya validadas (credentialsttl) y seguiría dejándole navegar.
    if not user.enabled:
        purge_credentials()

    return user
