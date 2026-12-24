"""Cuotas de navegación: mide el consumo de cada usuario (local o LDAP)
leyendo el access.log y aplica la acción configurada (cortar la
navegación o limitar la velocidad) al agotarse, reseteando sola al
empezar el siguiente periodo (diario/semanal/mensual).

La cuota vive por nombre de usuario en su propia tabla (NavigationQuota,
ver ese modelo), no como columnas de ProxyUser: un usuario LDAP no tiene
fila en esa tabla, así que atar la cuota ahí lo dejaba afuera. Al
aplicar/revertir una acción, este módulo resuelve contra cuál de las dos
tablas (ProxyUser o LdapUser) corresponde actuar -son mecanismos de
deshabilitado distintos (htpasswd local vs. allow-list de LDAP), ver
_resolver_identidad().

Mismo patrón que syslog_service.py para leer el log: un hilo de fondo que
lo sigue como `tail -f` (ver log_service.read_new_lines), siempre activo
-no hace nada mientras no haya ninguna cuota configurada, igual que el
resto de mecanismos "apagados hasta que el admin los activa a
propósito". Usa su propio archivo de offset porque avanza a su propio
ritmo, independiente del de syslog.
"""

import calendar
import logging
import threading
import time
from datetime import datetime, timedelta

from sqlalchemy import func

from app.database import SessionLocal
from app.models.navigation_quota import NavigationQuota
from app.models.group_quota import GroupQuota
from app.models.proxy_user import ProxyUser
from app.models.ldap_user import LdapUser
from app.models.user_group import UserGroup, UserGroupMember
from app.models.acl import Acl
from app.models.delay_pool import DelayPool
from app.models.audit_log import AuditLog
from app.services.log_service import fin_del_log, read_new_lines, parse_line
from app.utils import estado
from app.services.config_state import mark_dirty
from app.utils import utcnow

logger = logging.getLogger(__name__)

# Ni en /tmp: en instalación nativa el servicio corre con PrivateTmp=yes
# (systemd), así que /tmp se recrea vacío en cada arranque -perder el
# offset ahí hace que el próximo tick relea el access.log ENTERO desde el
# principio como si fuera todo tráfico nuevo, e infle quota_bytes_used con
# meses de consumo histórico de golpe (confirmado en vivo: una cuota recién
# creada mostró >50MB de "consumo" tras un simple reinicio del backend).
# Mismo criterio que metrics_service.py con .network_state.json -ver
# también la auditoría de seguridad de septiembre (hallazgo 05-004): una
# ruta fija y adivinable en /tmp, compartido con el resto del sistema en
# instalación nativa, es además un vector de symlink.
_STATE_FILE = ".quota_offset_state.json"  # dentro de STATE_DIR, ver app/utils/estado.py
_POLL_SECONDS = 15.0
_SISTEMA = "Cuota de navegación"

PERIODOS_VALIDOS = ("daily", "weekly", "monthly")
ACCIONES_VALIDAS = ("cut", "throttle")

# A partir de que porcentaje del limite se avisa en el dashboard que un
# usuario esta por agotar su cuota -umbral orientativo, no configurable
# todavia: "cerca de" antes de que la accion ya se haya aplicado, no
# despues (eso ya se ve en la propia fila del usuario en Gestion > Usuarios).
UMBRAL_RIESGO = 0.8


def contar_cuotas_en_riesgo(db) -> int:
    """Cuantos usuarios o grupos con cuota activa ya consumieron 80% o mas
    de su limite, sin que la accion se haya aplicado todavia -para el
    dashboard."""
    if db is None:
        return 0
    en_riesgo = 0
    for q in db.query(NavigationQuota).all():
        if q.quota_action_applied or not q.quota_bytes:
            continue
        if (q.quota_bytes_used or 0) / q.quota_bytes >= UMBRAL_RIESGO:
            en_riesgo += 1
    for q in db.query(GroupQuota).all():
        if q.quota_action_applied or not q.quota_bytes:
            continue
        if (q.quota_bytes_used or 0) / q.quota_bytes >= UMBRAL_RIESGO:
            en_riesgo += 1
    return en_riesgo


def _load_offset() -> int:
    datos = estado.leer_json(_STATE_FILE)
    if not isinstance(datos, dict):
        # Sin posicion previa se empieza al final: releer desde 0 imputaria todo el log historico de golpe.
        return fin_del_log()
    return int(datos.get("offset", 0))


def _save_offset(offset: int) -> None:
    estado.guardar_json(_STATE_FILE, {"offset": offset})


def proximo_reinicio(inicio: datetime, period: str) -> datetime:
    """Cuándo se restablece la cuota, alineado al CALENDARIO (hora local del
    servidor): 'daily' a la medianoche, 'weekly' el lunes a las 00:00,
    'monthly' el día 1 a las 00:00. Devuelve UTC sin zona, como el resto de
    fechas guardadas en la base.

    Antes el periodo corría desde el momento en que se creó la cuota (una
    cuota «diaria» creada a las 15:00 se restablecía a las 15:00 del día
    siguiente, no a la medianoche): un usuario cortado a las 23:00 seguía
    cortado pasadas las 00:00 y parecía que el restablecimiento no
    funcionaba, cuando solo corría con otro reloj.

    La zona horaria se elige en Sistema → Configuración (por defecto, la del
    sistema): si el servidor está en UTC y la oficina no, conviene elegirla.
    """
    from app.services import timezone_service as tzs
    local = tzs.utc_naive_a_local(inicio)
    hoy = local.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "weekly":
        dia = hoy.date() + timedelta(days=7 - local.weekday())
    elif period == "monthly":
        dia = (hoy.replace(day=1) + timedelta(days=32)).replace(day=1).date()
    else:  # 'daily' y cualquier valor inesperado, por seguridad
        dia = hoy.date() + timedelta(days=1)
    # Se arma la medianoche del día destino en la zona (no `hoy + 24 h`, que se
    # desfasaría una hora en los cambios de horario de verano).
    frontera = datetime(dia.year, dia.month, dia.day, tzinfo=local.tzinfo)
    return tzs.local_a_utc_naive(frontera)


def anotar_reinicio(cuota) -> None:
    """Deja en la fila (sin persistir) `quota_next_reset`, para las respuestas de la API."""
    inicio = cuota.quota_period_started_at
    cuota.quota_next_reset = proximo_reinicio(inicio, cuota.quota_period) if inicio else None


def siguiente_inicio_periodo(inicio: datetime, period: str) -> datetime:
    """Cuándo arranca el próximo periodo. 'monthly' respeta meses de
    distinta longitud (el 31 de enero + 1 mes cae el 28 o 29 de febrero,
    no un 3 de marzo inventado por sumar 30 días a lo bruto)."""
    if period == "weekly":
        return inicio + timedelta(days=7)
    if period == "monthly":
        mes = inicio.month + 1
        anio = inicio.year + (mes - 1) // 12
        mes = ((mes - 1) % 12) + 1
        dia = min(inicio.day, calendar.monthrange(anio, mes)[1])
        return inicio.replace(year=anio, month=mes, day=dia)
    return inicio + timedelta(days=1)  # 'daily' (y cualquier valor inesperado, por seguridad)


def _resolver_identidad(db, username: str):
    """(tipo, fila) del dueño real de este nombre de usuario, o (None,
    None) si no corresponde a ningún usuario existente (ej. se borró
    después de configurarle la cuota). Si por algún motivo el mismo
    nombre existe como local Y como LDAP, gana el local -es la cuenta que
    de verdad se autentica contra Squid, la de LDAP en ese caso sería una
    coincidencia de nombre, no la misma identidad."""
    local = db.query(ProxyUser).filter(ProxyUser.username == username).first()
    if local:
        return "local", local
    ldap = db.query(LdapUser).filter(LdapUser.username == username).first()
    if ldap:
        return "ldap", ldap
    return None, None


def _acl_name_cuota(quota: NavigationQuota) -> str:
    """Nombre de ACL exclusivo de este mecanismo, por id de la cuota y no
    por nombre de usuario: los nombres de usuario admiten '.', las ACLs de
    Squid no (ver squid_names.NAME_PATTERN)."""
    return f"cuota_usuario_{quota.id}"


def _asegurar_acl_usuario(db, quota: NavigationQuota) -> str:
    """Crea (o reutiliza) la ACL proxy_auth que apunta a este usuario,
    para poder aplicarle un delay pool. No usa la lógica de creación de
    ACLs de la interfaz -esto corre en un hilo de fondo, sin admin ni
    request HTTP detrás."""
    nombre = _acl_name_cuota(quota)
    acl = db.query(Acl).filter(Acl.name == nombre).first()
    if not acl:
        acl = Acl(
            name=nombre, type="proxy_auth", value=quota.username,
            description=f"Cuota de navegación: {quota.username}", enabled=True,
        )
        db.add(acl)
        db.flush()
    elif acl.value != quota.username:
        acl.value = quota.username
    return nombre


def _cortar(db, quota: NavigationQuota) -> None:
    tipo, cuenta = _resolver_identidad(db, quota.username)
    if tipo is None:
        logger.warning(
            f"Cuota agotada para '{quota.username}', pero ese usuario ya no existe -no hay a quién cortar."
        )
        return

    if tipo == "local":
        from app.services.squid_service import write_passwd_file, write_digest_file, realm_actual, purge_credentials
        cuenta.enabled = False
        db.add(AuditLog(
            admin_id=None, admin_username=_SISTEMA,
            action="toggle", entity="proxy_user", entity_id=cuenta.id,
            old_value=f"Cuota de navegación agotada (periodo {quota.quota_period})",
            new_value="False",
        ))
        db.flush()
        write_passwd_file(db)
        write_digest_file(db, realm_actual(db))
        db.commit()
        # Igual que el interruptor manual: sin esto, un usuario ya
        # autenticado sigue navegando hasta que Squid re-valide sus
        # credenciales por su cuenta (credentialsttl, hasta 2 horas).
        purge_credentials()
    else:
        from app.services.squid_service import write_ldap_aux_files, reload_squid, purge_credentials
        from app.models.ldap_config import LdapConfig
        cuenta.enabled = False
        db.add(AuditLog(
            admin_id=None, admin_username=_SISTEMA,
            action="toggle", entity="ldap_user", entity_id=cuenta.id,
            old_value=f"Cuota de navegación agotada (periodo {quota.quota_period})",
            new_value="False",
        ))
        db.commit()
        config = db.query(LdapConfig).first()
        permitidos = [u.username for u in db.query(LdapUser).filter(LdapUser.enabled == True).all()]  # noqa: E712
        write_ldap_aux_files(config, permitidos)
        reload_squid()
        purge_credentials()

    logger.info(f"Cuota agotada: usuario '{quota.username}' ({tipo}) deshabilitado")


def _limitar(db, quota: NavigationQuota) -> None:
    from app.services.squid_service import apply_squid_config

    nombre_acl = _asegurar_acl_usuario(db, quota)
    velocidad = quota.quota_throttle_bytes_per_sec or 51200
    pool = db.query(DelayPool).filter(DelayPool.quota_id == quota.id).first()
    es_nuevo = pool is None
    if es_nuevo:
        pool = DelayPool(quota_id=quota.id, pool_class=1)
        db.add(pool)
    pool.acl_name = nombre_acl
    pool.pool_class = 1
    pool.parameters = f"{velocidad}/{velocidad}"
    pool.description = f"Cuota de navegación agotada: {quota.username}"
    pool.enabled = True
    db.flush()
    db.add(AuditLog(
        admin_id=None, admin_username=_SISTEMA,
        action="create" if es_nuevo else "update", entity="delay_pool", entity_id=pool.id,
        new_value=f"{quota.username} limitado a {velocidad} B/s por cuota agotada",
    ))
    db.commit()
    mark_dirty()
    resultado = apply_squid_config(db)
    if resultado["status"] != "ok":
        logger.error(
            f"No se pudo aplicar el límite de cuota para '{quota.username}': {resultado.get('message')}"
        )
    else:
        logger.info(f"Cuota agotada: usuario '{quota.username}' limitado a {velocidad} B/s")


def revertir_accion(db, quota: NavigationQuota) -> None:
    """Deshace lo que haya aplicado la cuota (cortar o limitar) -se llama
    tanto al empezar un periodo nuevo como cuando el admin quita o
    amplía la cuota a mano desde la API. Si el admin ya había reactivado
    al usuario por su cuenta mientras tanto, la parte de "cortar" es un
    no-op (enabled ya es True)."""
    tipo, cuenta = _resolver_identidad(db, quota.username)
    if tipo == "local" and quota.quota_action == "cut" and cuenta and not cuenta.enabled:
        from app.services.squid_service import write_passwd_file, write_digest_file, realm_actual
        cuenta.enabled = True
        db.add(AuditLog(
            admin_id=None, admin_username=_SISTEMA,
            action="toggle", entity="proxy_user", entity_id=cuenta.id,
            old_value="Nuevo periodo de cuota", new_value="True",
        ))
        db.flush()
        write_passwd_file(db)
        write_digest_file(db, realm_actual(db))
        db.commit()
    elif tipo == "ldap" and quota.quota_action == "cut" and cuenta and not cuenta.enabled:
        from app.services.squid_service import write_ldap_aux_files, reload_squid
        from app.models.ldap_config import LdapConfig
        cuenta.enabled = True
        db.add(AuditLog(
            admin_id=None, admin_username=_SISTEMA,
            action="toggle", entity="ldap_user", entity_id=cuenta.id,
            old_value="Nuevo periodo de cuota", new_value="True",
        ))
        db.commit()
        config = db.query(LdapConfig).first()
        permitidos = [u.username for u in db.query(LdapUser).filter(LdapUser.enabled == True).all()]  # noqa: E712
        write_ldap_aux_files(config, permitidos)
        reload_squid()

    pool = db.query(DelayPool).filter(DelayPool.quota_id == quota.id).first()
    if pool:
        from app.services.squid_service import apply_squid_config
        db.delete(pool)
        db.commit()
        mark_dirty()
        apply_squid_config(db)


def _avisar_cuota(db, quota) -> None:
    """Notifica (email/Telegram, si el evento está activo) que una cuota se agotó."""
    try:
        from app.services.notification_service import notify_now
        nombre = getattr(quota, "username", None) or getattr(quota, "group_name", "")
        tipo = "usuario" if hasattr(quota, "username") else "grupo"
        accion = "limitada la velocidad" if quota.quota_action == "throttle" else "cortado el acceso"
        usado = quota.quota_bytes_used / 1048576
        limite = quota.quota_bytes / 1048576
        notify_now(
            db, "quota_reached", f"SquidManager: cuota agotada ({nombre})",
            f"El {tipo} {nombre} llegó a su cuota {_PERIODOS.get(quota.quota_period, quota.quota_period)}: "
            f"{usado:,.0f} MB de {limite:,.0f} MB. Se ha {accion}. "
            f"Se restablece en el próximo reinicio del periodo.",
        )
    except Exception as e:  # un fallo al avisar no debe frenar el control de cuotas
        logger.warning(f"No se pudo notificar la cuota agotada: {e}")


_PERIODOS = {"daily": "diaria", "weekly": "semanal", "monthly": "mensual"}


def _procesar_cuota(db, quota: NavigationQuota, ahora: datetime) -> None:
    if not quota.quota_period_started_at:
        quota.quota_period_started_at = ahora
        db.commit()
        return

    siguiente = proximo_reinicio(quota.quota_period_started_at, quota.quota_period)
    if ahora >= siguiente:
        if quota.quota_action_applied:
            revertir_accion(db, quota)
        quota.quota_bytes_used = 0
        quota.quota_period_started_at = ahora
        quota.quota_action_applied = False
        quota.quota_exceeded_at = None
        db.commit()
        return

    if not quota.quota_action_applied and quota.quota_bytes_used >= quota.quota_bytes:
        if quota.quota_action == "throttle":
            _limitar(db, quota)
        else:
            _cortar(db, quota)
        quota.quota_action_applied = True
        quota.quota_exceeded_at = ahora
        db.commit()
        _avisar_cuota(db, quota)


def _miembros_actuales(db, group_name: str) -> list[str]:
    return [
        m.username for m in db.query(UserGroupMember)
        .join(UserGroup, UserGroup.id == UserGroupMember.group_id)
        .filter(UserGroup.name == group_name).all()
    ]


def _cortar_grupo(db, quota: GroupQuota) -> None:
    """Deshabilita a TODOS los miembros actuales del grupo -una sola
    consulta (no una por usuario) y una sola reescritura de
    squid_passwd/purga de credenciales al final: son solo cuentas locales
    (ver el docstring de GroupQuota sobre por qué), así que no hace falta
    la resolución local/LDAP que sí necesita _cortar()."""
    from app.services.squid_service import write_passwd_file, write_digest_file, realm_actual, purge_credentials

    miembros = _miembros_actuales(db, quota.group_name)
    cuentas = db.query(ProxyUser).filter(ProxyUser.username.in_(miembros)).all() if miembros else []
    afectados = 0
    for cuenta in cuentas:
        if cuenta.enabled:
            cuenta.enabled = False
            db.add(AuditLog(
                admin_id=None, admin_username=_SISTEMA,
                action="toggle", entity="proxy_user", entity_id=cuenta.id,
                old_value=f"Cuota de grupo '{quota.group_name}' agotada (periodo {quota.quota_period})",
                new_value="False",
            ))
            afectados += 1
    if afectados:
        db.flush()
        write_passwd_file(db)
        write_digest_file(db, realm_actual(db))
    db.commit()
    if afectados:
        purge_credentials()
    logger.info(f"Cuota de grupo agotada: '{quota.group_name}' -{afectados} usuario(s) deshabilitado(s)")


def _limitar_grupo(db, quota: GroupQuota) -> None:
    """A diferencia de _limitar() (cuota individual, que necesita una ACL
    propia por cuota), un grupo local ya tiene su propia ACL proxy_auth
    declarada siempre en squid.conf (ver el bucle de grupos en
    config_generator.py) -el pool apunta directo a esa, sin crear ninguna
    ACL nueva."""
    from app.services.squid_service import apply_squid_config

    velocidad = quota.quota_throttle_bytes_per_sec or 51200
    pool = db.query(DelayPool).filter(DelayPool.group_quota_id == quota.id).first()
    es_nuevo = pool is None
    if es_nuevo:
        pool = DelayPool(group_quota_id=quota.id, pool_class=1)
        db.add(pool)
    pool.acl_name = quota.group_name
    pool.pool_class = 1
    pool.parameters = f"{velocidad}/{velocidad}"
    pool.description = f"Cuota de grupo agotada: {quota.group_name}"
    pool.enabled = True
    db.flush()
    db.add(AuditLog(
        admin_id=None, admin_username=_SISTEMA,
        action="create" if es_nuevo else "update", entity="delay_pool", entity_id=pool.id,
        new_value=f"Grupo '{quota.group_name}' limitado a {velocidad} B/s por cuota agotada",
    ))
    db.commit()
    mark_dirty()
    resultado = apply_squid_config(db)
    if resultado["status"] != "ok":
        logger.error(
            f"No se pudo aplicar el límite de cuota para el grupo '{quota.group_name}': {resultado.get('message')}"
        )
    else:
        logger.info(f"Cuota de grupo agotada: '{quota.group_name}' limitado a {velocidad} B/s")


def revertir_accion_grupo(db, quota: GroupQuota) -> None:
    """Deshace lo que haya aplicado la cuota de grupo -mismo criterio que
    revertir_accion(), para el caso de un pool compartido."""
    if quota.quota_action == "cut":
        from app.services.squid_service import write_passwd_file, write_digest_file, realm_actual

        miembros = _miembros_actuales(db, quota.group_name)
        cuentas = db.query(ProxyUser).filter(ProxyUser.username.in_(miembros)).all() if miembros else []
        reactivados = 0
        for cuenta in cuentas:
            if not cuenta.enabled:
                cuenta.enabled = True
                db.add(AuditLog(
                    admin_id=None, admin_username=_SISTEMA,
                    action="toggle", entity="proxy_user", entity_id=cuenta.id,
                    old_value="Nuevo periodo de cuota de grupo", new_value="True",
                ))
                reactivados += 1
        if reactivados:
            db.flush()
            write_passwd_file(db)
            write_digest_file(db, realm_actual(db))
        db.commit()

    pool = db.query(DelayPool).filter(DelayPool.group_quota_id == quota.id).first()
    if pool:
        from app.services.squid_service import apply_squid_config
        db.delete(pool)
        db.commit()
        mark_dirty()
        apply_squid_config(db)


def _procesar_cuota_grupo(db, quota: GroupQuota, ahora: datetime) -> None:
    """Mismo ciclo que _procesar_cuota(), para un GroupQuota."""
    if not quota.quota_period_started_at:
        quota.quota_period_started_at = ahora
        db.commit()
        return

    siguiente = proximo_reinicio(quota.quota_period_started_at, quota.quota_period)
    if ahora >= siguiente:
        if quota.quota_action_applied:
            revertir_accion_grupo(db, quota)
        quota.quota_bytes_used = 0
        quota.quota_period_started_at = ahora
        quota.quota_action_applied = False
        quota.quota_exceeded_at = None
        db.commit()
        return

    if not quota.quota_action_applied and quota.quota_bytes_used >= quota.quota_bytes:
        if quota.quota_action == "throttle":
            _limitar_grupo(db, quota)
        else:
            _cortar_grupo(db, quota)
        quota.quota_action_applied = True
        quota.quota_exceeded_at = ahora
        db.commit()
        _avisar_cuota(db, quota)


def _acumular_consumo(db, lines: list[str]) -> None:
    if not lines:
        return
    # Sin distinguir mayúsculas, como la sincronización LDAP: Squid registra el nombre tal como se escribió al
    # autenticarse, y «Ana» no puede escapar a la cuota de «ana» (auditoría 2026-12-24, DAT-5).
    consumo: dict[str, int] = {}
    for linea in lines:
        entrada = parse_line(linea)
        if entrada and entrada.get("user") and entrada.get("bytes"):
            u = entrada["user"].lower()
            consumo[u] = consumo.get(u, 0) + entrada["bytes"]
    if not consumo:
        return

    cuotas = (
        db.query(NavigationQuota)
        .filter(func.lower(NavigationQuota.username).in_(consumo.keys()))
        .all()
    )
    for quota in cuotas:
        quota.quota_bytes_used = (quota.quota_bytes_used or 0) + consumo[quota.username.lower()]

    # Cuotas de grupo (pool compartido): solo grupos LOCALES con una cuota
    # configurada -para cada miembro con tráfico nuevo, a qué grupo(s) con
    # cuota pertenece, y sumarlo al pool que comparte con el resto.
    cuotas_por_grupo = {gq.group_name: gq for gq in db.query(GroupQuota).all()}
    if cuotas_por_grupo:
        for username, group_name in _grupos_con_cuota_de(db, list(cuotas_por_grupo.keys()), list(consumo.keys())):
            gq = cuotas_por_grupo[group_name]
            gq.quota_bytes_used = (gq.quota_bytes_used or 0) + consumo[username.lower()]

    db.commit()


def _grupos_con_cuota_de(db, grupos_con_cuota: list[str], usernames: list[str]) -> list[tuple[str, str]]:
    """(username, nombre_de_grupo) para cada miembro de `usernames` que
    pertenece a alguno de `grupos_con_cuota`. Separada de
    _acumular_consumo() para poder testear la suma de consumo por grupo
    sin tener que simular el JOIN de SQLAlchemy."""
    return (
        db.query(UserGroupMember.username, UserGroup.name)
        .join(UserGroup, UserGroup.id == UserGroupMember.group_id)
        .filter(UserGroup.name.in_(grupos_con_cuota), func.lower(UserGroupMember.username).in_(usernames))
        .all()
    )


def _tick() -> None:
    db = SessionLocal()
    try:
        offset = _load_offset()
        lines, new_offset = read_new_lines(offset)
        _acumular_consumo(db, lines)
        _save_offset(new_offset)

        ahora = utcnow()
        for quota in db.query(NavigationQuota).all():
            try:
                _procesar_cuota(db, quota, ahora)
            except Exception as e:
                db.rollback()
                logger.error(f"Error procesando la cuota de '{quota.username}': {e}")
        for quota in db.query(GroupQuota).all():
            try:
                _procesar_cuota_grupo(db, quota, ahora)
            except Exception as e:
                db.rollback()
                logger.error(f"Error procesando la cuota del grupo '{quota.group_name}': {e}")
    finally:
        db.close()


def _loop() -> None:
    logger.info("Seguidor de cuotas de navegación iniciado")
    while True:
        try:
            _tick()
        except Exception as e:
            logger.error(f"Error en el seguidor de cuotas de navegación: {e}")
        time.sleep(_POLL_SECONDS)


def start_quota_tracker() -> None:
    """Arranca el hilo de fondo una sola vez, al iniciar el backend."""
    thread = threading.Thread(target=_loop, name="quota-tracker", daemon=True)
    thread.start()


def _epoch(dt) -> int | None:
    return calendar.timegm(dt.timetuple()) if dt else None


def cuotas_excedidas(db) -> list[dict]:
    """Cuotas (individuales y de grupo) que ya llegaron o pasaron su
    límite -para la pestaña "Cuota excedida" de Actividad de red y su
    reporte en PDF. Reusa el mismo criterio que `_procesar_cuota`/
    `_procesar_cuota_grupo` para "se agotó" (bytes_used >= bytes), no un
    umbral aparte -si acá se ve una fila, es porque quota_service ya
    debería haberle aplicado (o estar por aplicarle) la acción configurada.
    Ordenadas por consumo real (para poder listar cuotas con distinto
    límite bajo un mismo criterio de urgencia), no alfabéticamente.
    """
    filas: list[dict] = []
    for q in db.query(NavigationQuota).all():
        if q.quota_bytes > 0 and q.quota_bytes_used >= q.quota_bytes:
            filas.append({
                "tipo": "usuario", "nombre": q.username,
                "quota_bytes": q.quota_bytes, "quota_bytes_used": q.quota_bytes_used,
                "quota_period": q.quota_period, "quota_action": q.quota_action,
                "quota_action_applied": q.quota_action_applied,
                "excedida_en": _epoch(q.quota_exceeded_at),
                "proximo_reinicio": _epoch(proximo_reinicio(q.quota_period_started_at, q.quota_period)) if q.quota_period_started_at else None,
            })
    for q in db.query(GroupQuota).all():
        if q.quota_bytes > 0 and q.quota_bytes_used >= q.quota_bytes:
            filas.append({
                "tipo": "grupo", "nombre": q.group_name,
                "quota_bytes": q.quota_bytes, "quota_bytes_used": q.quota_bytes_used,
                "quota_period": q.quota_period, "quota_action": q.quota_action,
                "quota_action_applied": q.quota_action_applied,
                "excedida_en": _epoch(q.quota_exceeded_at),
                "proximo_reinicio": _epoch(proximo_reinicio(q.quota_period_started_at, q.quota_period)) if q.quota_period_started_at else None,
            })
    filas.sort(key=lambda f: f["quota_bytes_used"] / f["quota_bytes"], reverse=True)
    return filas
