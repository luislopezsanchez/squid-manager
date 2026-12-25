"""Validación de los identificadores y valores que acaban en squid.conf.

Todo lo que el usuario escribe en el panel (nombres de ACL, de grupo, valores,
listas de ACLs de una regla) se interpola tal cual en el fichero de
configuración de Squid. Sin validar, un salto de línea dentro de un valor
inserta directivas arbitrarias — por ejemplo un `http_access allow all` que
anula toda la política. Y un nombre que coincida con una ACL interna de la
plantilla la pisa en silencio.
"""

import re

from fastapi import HTTPException

# Squid acepta nombres bastante libres; aquí se restringe a algo predecible.
NAME_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")

# Nombres que la plantilla ya define. Reutilizarlos cambia el comportamiento
# de las reglas base sin que el usuario se dé cuenta.
RESERVED_NAMES = {
    "all", "localhost", "to_localhost", "localnet", "manager",
    "SSL_ports", "Safe_ports", "CONNECT", "authenticated",
    "step1", "step2", "step3", "ssl_exclude", "exentos_auth_dominio",
}

# Tipos de ACL admitidos. Cualquier otro se rechaza en lugar de escribirse.
ALLOWED_ACL_TYPES = {
    "src", "dst", "srcdomain", "dstdomain", "srcdom_regex", "dstdom_regex",
    "url_regex", "urlpath_regex", "port", "myport", "proto", "method",
    "browser", "referer_regex", "time", "maxconn", "max_user_ip",
    "proxy_auth", "proxy_auth_regex", "ident", "arp", "req_mime_type",
    "rep_mime_type", "http_status", "snmp_community", "localport",
    "ssl::server_name", "ssl::server_name_regex", "at_step",
}

# Caracteres que romperían la línea o inyectarían otra directiva.
_FORBIDDEN_IN_VALUE = re.compile(r"[\r\n\x00]")


def validate_name(name: str, kind: str = "ACL") -> str:
    """Valida un nombre de ACL o de grupo. Devuelve el nombre ya limpio."""
    name = (name or "").strip()
    if not NAME_PATTERN.match(name):
        raise HTTPException(
            400,
            detail=(
                f"Nombre de {kind} inválido: usa entre 1 y 64 caracteres, "
                "empieza por una letra y combina solo letras, números, guion "
                "y guion bajo."
            ),
        )
    if name in RESERVED_NAMES:
        raise HTTPException(
            400,
            detail=f"'{name}' es un nombre reservado por Squid. Elige otro.",
        )
    if name.startswith("sni_"):
        raise HTTPException(
            400,
            detail="El prefijo 'sni_' lo usa SquidManager para las reglas HTTPS. Elige otro nombre.",
        )
    return name


# Usuario dentro de una ACL proxy_auth, de la allow-list o de una cuota: un único token de squid.conf. Sin
# espacios ni control (partirían la línea), sin comillas (Squid leería un archivo), sin '-' ni '#' al inicio
# (opción de la ACL o comentario). Más laxo que el de usuarios locales: los de LDAP llevan '@', '\' o tildes.
USUARIO_ACL_PATTERN = re.compile(r"""^[^\s"'#\-\x00-\x1f\x7f][^\s"'\x00-\x1f\x7f]{0,254}$""")


def es_usuario_acl(username) -> bool:
    return isinstance(username, str) and bool(USUARIO_ACL_PATTERN.match(username))


def validate_member_username(username, field: str = "nombre de usuario") -> str:
    """Valida un usuario que acabará como token en squid.conf (miembro de grupo, LDAP, cuota)."""
    username = username.strip() if isinstance(username, str) else ""
    if not es_usuario_acl(username):
        raise HTTPException(
            400,
            detail=(
                f"El {field} «{username[:64]}» no es válido: sin espacios ni comillas, "
                "y sin empezar por '-' o '#'."
            ),
        )
    return username


def validate_acl_type(acl_type: str) -> str:
    """Valida el tipo de ACL contra la lista de tipos admitidos."""
    acl_type = (acl_type or "").strip()
    if acl_type not in ALLOWED_ACL_TYPES:
        raise HTTPException(
            400,
            detail=f"Tipo de ACL no admitido: '{acl_type}'.",
        )
    return acl_type


def validate_value(value: str, field: str = "valor") -> str:
    """Valida el valor de una ACL: una sola línea, sin caracteres de control."""
    value = (value or "").strip()
    if not value:
        raise HTTPException(400, detail=f"El {field} no puede estar vacío.")
    if _FORBIDDEN_IN_VALUE.search(value):
        raise HTTPException(
            400,
            detail=f"El {field} no puede contener saltos de línea.",
        )
    if value.startswith("#"):
        raise HTTPException(400, detail=f"El {field} no puede empezar por '#'.")
    return value


# Ajustes que son rutas donde Squid ESCRIBE (con su usuario): solo dentro de sus directorios (auditoría 2026-12-24,
# INJ-4). Antes valía cualquier ruta en la que el usuario de Squid pudiera escribir.
_RUTAS_SQUID = {"access_log": "/var/log/squid", "cache_log": "/var/log/squid", "cache_store_log": "/var/log/squid",
                "cache_dir": "/var/spool/squid"}


def validate_setting_value(key: str, value: str, field: str = "valor") -> str:
    """`validate_value` y, para los ajustes que son rutas de Squid, que la ruta quede dentro de su directorio."""
    import posixpath

    value = validate_value(value, field)
    base = _RUTAS_SQUID.get(key)
    if base is None or (key == "cache_store_log" and value == "none"):
        return value
    partes = value.split()
    # cache_dir: «tipo ruta tamaño L1 L2»; los logs: «ruta [formato]».
    ruta = partes[1] if key == "cache_dir" and len(partes) > 1 else partes[0]
    normal = posixpath.normpath(ruta)
    if not ruta.startswith("/") or ".." in ruta.split("/") or not (normal == base or normal.startswith(base + "/")):
        raise HTTPException(400, detail=f"El {field} debe ser una ruta dentro de {base}.")
    return value


def validate_acl_value(value: str, field: str = "valor") -> str:
    """Valor de una ACL 'inline': una línea y sin comillas (entre comillas Squid lee un archivo del servidor)."""
    value = validate_value(value, field)
    if '"' in value or "'" in value:
        raise HTTPException(400, detail="El valor de una ACL no puede llevar comillas.")
    return value


def validate_acl_names(acl_names: str, known: set[str]) -> str:
    """Valida la lista de ACLs de una regla contra las que existen de verdad.

    `known` son los nombres de ACL y de grupo definidos, más los internos de
    la plantilla. Se admite el prefijo '!' para negar.
    """
    acl_names = validate_value(acl_names, "listado de ACLs")
    names = acl_names.split()
    unknown = []
    for raw in names:
        bare = raw[1:] if raw.startswith("!") else raw
        if not bare:
            raise HTTPException(400, detail="Hay un '!' sin ACL detrás.")
        if not NAME_PATTERN.match(bare):
            raise HTTPException(400, detail=f"Nombre de ACL inválido en la regla: '{raw}'.")
        if bare not in known:
            unknown.append(bare)
    if unknown:
        raise HTTPException(
            400,
            detail=(
                "La regla usa ACLs o grupos que no existen: "
                + ", ".join(sorted(set(unknown)))
            ),
        )
    return " ".join(names)


def find_references(db, name: str) -> list[str]:
    """Busca dónde se usa una ACL o un grupo antes de borrarlo o renombrarlo.

    Sin esta comprobación, borrar una ACL dejaba reglas apuntando a un nombre
    inexistente y Squid rechazaba el fichero entero con «ACL not found».

    Devuelve descripciones legibles de cada uso.
    """
    from app.models.access_rule import AccessRule
    from app.models.delay_pool import DelayPool

    used_in = []

    for rule in db.query(AccessRule).all():
        names = {n.lstrip("!") for n in (rule.acl_names or "").split()}
        if name in names:
            used_in.append(f"regla de acceso «{rule.action} {rule.acl_names}»")

    for pool in db.query(DelayPool).all():
        usadas = set((pool.acl_names or "").split()) | {(pool.acl_name or "").strip()}
        if name in usadas:
            used_in.append(f"regla de ancho de banda #{pool.id}")

    return used_in


def usos_de_todas(db) -> dict[str, list[str]]:
    """{nombre de ACL: [dónde se usa]} de todas las ACLs en uso, en una sola pasada
    (la pantalla de ACLs la usa para marcar cuáles están en uso)."""
    from app.models.access_rule import AccessRule
    from app.models.delay_pool import DelayPool

    usos: dict[str, list[str]] = {}
    for rule in db.query(AccessRule).all():
        for n in {n.lstrip("!") for n in (rule.acl_names or "").split()}:
            usos.setdefault(n, []).append(f"regla de acceso «{rule.action} {rule.acl_names}»")
    for pool in db.query(DelayPool).all():
        for n in set((pool.acl_names or "").split()) | {(pool.acl_name or "").strip()}:
            if n:
                usos.setdefault(n, []).append(f"regla de ancho de banda #{pool.id}")
    return usos


def ensure_not_referenced(db, name: str, action: str = "eliminar") -> None:
    """Aborta la operación si el nombre está en uso, diciendo dónde."""
    used_in = find_references(db, name)
    if used_in:
        raise HTTPException(
            409,
            detail=(
                f"No se puede {action} «{name}» porque está en uso: "
                + "; ".join(used_in[:5])
                + (f" y {len(used_in) - 5} más" if len(used_in) > 5 else "")
                + ". Quita primero esas referencias."
            ),
        )


# Un dominio válido para dstdomain: letras, dígitos, guion y punto, con un
# '.' inicial opcional (Squid lo usa para "este dominio y sus subdominios").
# Deliberadamente más estricto que un hostname RFC completo: es mejor
# rechazar una línea rara de un archivo subido y que el admin la revise, que
# aceptarla y que termine siendo, sin querer, una directiva distinta dentro
# del archivo que arma build_acl_list_file().
_DOMINIO_PATTERN = re.compile(r"^\.?[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$")

MAX_DOMINIOS_POR_CARGA = 10_000_000  # cortafuegos ante un archivo descomunal por error
# Subido de 200_000 en la fase de externalización de ACLs (migración 0023):
# antes, guardar el valor en la BD y reescribirlo en cada apply hacía que
# cualquier límite más alto fuera contraproducente. Con el archivo en disco
# como fuente de verdad, el límite real ya no es este número sino cuánta
# memoria tolera validar la lista en Python (ver validar_lista_dominios) -
# eso sigue siendo O(n) y todavía no está pensado para streaming.


def validar_lista_dominios(lineas: list[str]) -> tuple[list[str], list[str]]:
    """Filtra una lista de líneas candidatas a dominio.

    Pensado para archivos subidos por un admin (una blocklist descargada de
    algún lado, exportada de otra herramienta...), no para el valor de una
    ACL ya validada por otro camino. Devuelve (válidos sin duplicar,
    rechazados) en vez de abortar ante la primera línea rara: un archivo de
    miles de dominios con dos o tres líneas basura no debería descartarse
    entero, pero el admin sí tiene que enterarse de cuáles se ignoraron.
    """
    vistos: set[str] = set()
    validos: list[str] = []
    rechazados: list[str] = []

    for cruda in lineas:
        linea = cruda.strip()
        if not linea or linea.startswith("#"):
            continue
        if len(linea) > 253 or not _DOMINIO_PATTERN.match(linea):
            rechazados.append(cruda.rstrip("\n"))
            continue
        clave = linea.lower()
        if clave in vistos:
            continue
        vistos.add(clave)
        validos.append(linea)

    return validos, rechazados


# Tipos que admiten carga masiva desde un archivo (una entrada por linea). El resto (time, proto, method,
# maxconn...) son valores cortos y fijos que no se importan en masa.
TIPOS_DOMINIO = ("dstdomain", "dstdom_regex")
TIPOS_CARGA_MASIVA = TIPOS_DOMINIO + ("src", "dst", "url_regex", "urlpath_regex", "port")
_MAX_LARGO_REGEX = 1000


def _entrada_ip_valida(linea: str) -> bool:
    """IP, red CIDR/mascara o rango `a-b` (IPv4 o IPv6), las formas que Squid admite en src/dst."""
    import ipaddress

    try:
        if "-" in linea:
            ini, fin = (x.strip() for x in linea.split("-", 1))
            a, b = ipaddress.ip_address(ini), ipaddress.ip_address(fin)
            return a.version == b.version and int(a) <= int(b)
        ipaddress.ip_network(linea, strict=False)
        return True
    except ValueError:
        return False


def _entrada_puerto_valida(linea: str) -> bool:
    partes = linea.split("-")
    if len(partes) > 2 or not all(p.isdigit() for p in partes):
        return False
    nums = [int(p) for p in partes]
    return all(0 <= n <= 65535 for n in nums) and nums == sorted(nums)


def _entrada_regex_valida(linea: str) -> bool:
    """Sin espacios (en una ACL 'inline' los valores se separan por espacio) y que compile."""
    import re

    if len(linea) > _MAX_LARGO_REGEX or re.search(r"\s", linea):
        return False
    try:
        re.compile(linea)
    except re.error:
        return False
    return True


def validar_lista_por_tipo(acl_type: str, lineas: list[str]) -> tuple[list[str], list[str]]:
    """Como validar_lista_dominios, pero para cualquier tipo de TIPOS_CARGA_MASIVA.

    Devuelve (validos sin duplicar, rechazados): una linea mala no descarta el archivo, pero el admin ve cuales
    se ignoraron. Los regex se comprueban con `re` de Python, que acepta algo mas que el POSIX de Squid: lo
    que Squid no entienda lo detecta `squid -k parse` al aplicar, antes de recargar.
    """
    # Comentario al final de la linea («192.168.17.104 # equipo de Juan»): muy comun en listas hechas a mano.
    # Se descarta; ninguna entrada valida lleva espacio seguido de «#».
    originales = {}
    limpias = []
    for cruda in lineas:
        limpia = re.split(r"\s+#", cruda, maxsplit=1)[0]
        originales.setdefault(limpia, cruda)
        limpias.append(limpia)
    lineas = limpias
    if acl_type in TIPOS_DOMINIO:
        validos, malos = validar_lista_dominios(lineas)
        return validos, [originales.get(m, m) for m in malos]
    comprobar = {
        "src": _entrada_ip_valida, "dst": _entrada_ip_valida,
        "port": _entrada_puerto_valida,
        "url_regex": _entrada_regex_valida, "urlpath_regex": _entrada_regex_valida,
    }[acl_type]
    insensible = acl_type in ("src", "dst")
    vistos: set[str] = set()
    validos: list[str] = []
    rechazados: list[str] = []
    for cruda in lineas:
        linea = cruda.strip()
        if not linea or linea.startswith("#"):
            continue
        if not comprobar(linea):
            rechazados.append(originales.get(cruda, cruda).rstrip("\n"))
            continue
        clave = linea.lower() if insensible else linea
        if clave in vistos:
            continue
        vistos.add(clave)
        validos.append(linea)
    return validos, rechazados


def known_acl_names(db) -> set[str]:
    """Conjunto de nombres utilizables en una regla de acceso."""
    from app.models.acl import Acl
    from app.models.user_group import UserGroup

    names = set(RESERVED_NAMES)
    names.update(a[0] for a in db.query(Acl.name).all())
    names.update(g[0] for g in db.query(UserGroup.name).all())
    # Las ACLs de SNI se generan a partir de las de dominio.
    names.update(
        f"sni_{a[0]}"
        for a in db.query(Acl.name).filter(Acl.type.in_(("dstdomain", "dstdom_regex"))).all()
    )
    return names
