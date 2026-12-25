"""Modelo DelayPool: control de ancho de banda (delay pools de Squid)."""

from app.utils import utcnow
from sqlalchemy import Column, Integer, String, DateTime, Boolean, Text, ForeignKey, BigInteger
from app.database import Base


class DelayPool(Base):
    __tablename__ = "delay_pools"

    id = Column(Integer, primary_key=True, index=True)
    # Clase 1-5
    pool_class = Column(Integer, nullable=False)
    # Parámetros en formato Squid: "rate/limit" o "rate/limit rate/limit"
    parameters = Column(Text, nullable=False)
    # ACL asociada a este pool
    acl_name = Column(String(100), nullable=True)
    description = Column(String(255), nullable=True)
    enabled = Column(Boolean, default=True, nullable=False)
    # --- Regla «v2» (ver services/bandwidth_service.py). NULL en las reglas
    # antiguas y en los pools que gestiona quota_service, que siguen usando
    # pool_class/parameters/acl_name tal cual. ---
    # JSON [{"kind","value","acl"}]: a qué aplica la regla (varios objetos).
    targets = Column(Text, nullable=True)
    # ACLs resueltas de `targets`, separadas por espacio (para saber dónde se usa una ACL).
    acl_names = Column(Text, nullable=True)
    # Bytes por segundo de descarga.
    download_bps = Column(BigInteger, nullable=True)
    # True: el límite se reparte entre todo lo que cae en la regla. False: cada equipo tiene el suyo.
    shared = Column(Boolean, default=True, nullable=False)
    # No NULL solo en el pool que quota_service.py crea solo cuando un
    # usuario agota su cuota con la acción "limitar velocidad" -identifica
    # ese pool como propio para poder borrarlo al reiniciar el periodo, sin
    # arriesgarse a tocar un pool creado a mano. Apunta a NavigationQuota
    # (no a ProxyUser: una cuota puede ser de un usuario LDAP, que no tiene
    # fila en proxy_users). Ver migración 0030.
    quota_id = Column(Integer, ForeignKey("navigation_quotas.id", ondelete="CASCADE"), nullable=True, unique=True)
    # Mismo criterio que quota_id, para el "pool compartido" de un grupo
    # entero (ver GroupQuota): identifica el pool que gestiona
    # quota_service.py para ESE grupo, para poder borrarlo/reusarlo sin
    # arriesgarse a tocar un pool creado a mano.
    group_quota_id = Column(Integer, ForeignKey("group_quotas.id", ondelete="CASCADE"), nullable=True, unique=True)
    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)
