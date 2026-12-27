"""Modelo LdapConfig: configuración LDAP/Active Directory."""

from app.utils import utcnow
from app.crypto_service import EncryptedString
from sqlalchemy import Column, Integer, String, DateTime, Boolean, Text, true
from app.database import Base


class LdapConfig(Base):
    __tablename__ = "ldap_config"

    id = Column(Integer, primary_key=True, default=1)
    server_url = Column(String(255), nullable=False)  # ldaps://host:636 (ldap:// viaja sin cifrar)
    bind_dn = Column(String(255), nullable=False)     # cn=admin,dc=...
    # Cifrada en reposo con DATA_KEY (ver crypto_service.py) -antes en texto
    # plano, quien obtuviera un volcado de la base se la llevaba sin romper
    # nada (auditoria 2026-09-09, hallazgo 05-003).
    bind_password = Column(EncryptedString, nullable=False)
    search_base = Column(String(255), nullable=False)  # ou=users,dc=...
    user_filter = Column(String(255), nullable=False, default="(uid=%s)")
    # Filtro para "traer TODOS los usuarios" al sincronizar. Es distinto de
    # user_filter (que busca UNO por su nombre al hacer login): antes estaba
    # fijo en el codigo al filtro de Active Directory, y contra cualquier
    # otro directorio (OpenLDAP, FreeIPA...) no encontraba a nadie.
    sync_filter = Column(String(255), nullable=True, default="(&(objectCategory=person)(objectClass=user))")
    enabled = Column(Boolean, default=False, nullable=False)
    # ldaps:// y StartTLS verifican el certificado del servidor; `ca_cert` (PEM) es la CA propia del dominio, si no
    # la firma una CA pública (revisión externa 2026-12-25: antes no se verificaba nunca).
    verify_cert = Column(Boolean, default=True, server_default=true(), nullable=False)
    ca_cert = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)
