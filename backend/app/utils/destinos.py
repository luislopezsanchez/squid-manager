"""Destinos de las conexiones salientes que configura un administrador (auditoría 2026-12-24, INJ-3).

Los nodos centrales, la IA, LDAP, SMTP, syslog y las listas de categorías aceptaban cualquier IP. Se rechazan las redes de
SALIENTES_DENEGADAS (por defecto, link-local: los metadatos de la nube). Se comprueba al guardar y al probar; las
listas de categorías, además, en cada salto de una redirección.
"""
import ipaddress
import socket
from urllib.parse import urlsplit

from fastapi import HTTPException

from app.config import settings


def _redes():
    return [ipaddress.ip_network(r.strip(), strict=False) for r in settings.SALIENTES_DENEGADAS.split(",") if r.strip()]


def host_de(valor: str) -> str:
    """El host de una URL (http, ldap...) o un host a secas."""
    valor = (valor or "").strip()
    if "://" in valor:
        return urlsplit(valor).hostname or ""
    if valor.startswith("[") and "]" in valor:
        return valor[1:valor.index("]")]
    return valor.rsplit(":", 1)[0] if valor.count(":") == 1 else valor


def denegado(host: str) -> bool:
    """True si el host es, o resuelve a, una dirección de una red denegada. Un nombre que no resuelve no se rechaza:
    la conexión fallará por sí sola y no se impide guardar con el DNS caído."""
    if not host:
        return False
    try:
        direcciones = {ipaddress.ip_address(host)}
    except ValueError:
        try:
            direcciones = {ipaddress.ip_address(i[4][0].split("%")[0]) for i in socket.getaddrinfo(host, None)}
        except (OSError, ValueError):
            return False
    redes = _redes()
    return any(d in r for d in direcciones for r in redes if d.version == r.version)


def comprobar(valor: str, campo: str = "destino") -> None:
    if denegado(host_de(valor)):
        raise HTTPException(400, detail=f"El {campo} apunta a una red no permitida (SALIENTES_DENEGADAS).")
