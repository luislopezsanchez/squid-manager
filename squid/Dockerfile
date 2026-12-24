FROM ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09

ENV DEBIAN_FRONTEND=noninteractive

# Instalar dependencias para compilar Squid con SSL
RUN apt-get update && apt-get install -y \
    build-essential \
    libssl-dev \
    libcap-dev \
    libltdl-dev \
    libxml2-dev \
    libnetfilter-conntrack-dev \
    libexpat1-dev \
    libldap2-dev \
    libpam0g-dev \
    libdb-dev \
    libsasl2-dev \
    libkrb5-dev \
    pkg-config \
    wget \
    ca-certificates \
    apache2-utils \
    ldap-utils \
    openssl \
    python3 \
    python3-pip \
    cron \
    logrotate \
    && rm -rf /var/lib/apt/lists/*

# Instalar librerías Python para el helper de autenticación (local bcrypt + LDAP)
RUN pip3 install --no-cache-dir --break-system-packages bcrypt==4.2.1 ldap3==2.9.1

# Descargar y compilar Squid 6.12 con soporte SSL Bump (OpenSSL).
# Por HTTPS y con el checksum fijado a mano: sin esto, alguien en posición de
# MITM en la red de build puede sustituir el tarball por uno con código propio,
# que terminaría compilado dentro del binario del proxy.
ENV SQUID_SHA256=20d6c79214f75b5f889952ed79e1ab8b8c3f909b079671d77bb558a6f0b28625
# --disable-arch-native: configure activa por defecto -march=native y el binario quedaba optimizado para la CPU
# EXACTA donde se compila; al ejecutarse en otra (imagen construida en un servidor y usada en otro, o una VM que
# anuncia mal su CPU, como avisa el propio configure) moria con "Illegal instruction" (security_file_certgen).
RUN wget -q "https://www.squid-cache.org/Versions/v6/squid-6.12.tar.gz" -O /tmp/squid.tar.gz \
    && echo "${SQUID_SHA256}  /tmp/squid.tar.gz" | sha256sum -c - \
    && ls -la /tmp/squid.tar.gz \
    && cd /tmp && tar xzf squid.tar.gz \
    && cd squid-6.12 \
    && ./configure \
        --prefix=/usr \
        --sysconfdir=/etc/squid \
        --libexecdir=/usr/lib/squid \
        --localstatedir=/var \
        --datadir=/usr/share/squid \
        --with-default-user=proxy \
        --with-openssl \
        --enable-ssl-crtd \
        --enable-auth-basic=NCSA,LDAP,DB,getpwnam,fake \
        --enable-auth-digest=file,LDAP \
        --enable-auth-negotiate=kerberos \
        --enable-delay-pools \
        --enable-icap-client \
        --enable-follow-x-forwarded-for \
        --enable-storeio=ufs,aufs,diskd,rock \
        --enable-removal-policies=lru,heap \
        --enable-cache-digests \
        --enable-linux-netfilter \
        --with-filedescriptors=65536 \
        --with-large-files \
        --disable-arch-native \
    && make -j1 \
    && make install \
    && cp /tmp/squid-6.12/src/mime.conf /etc/squid/mime.conf 2>/dev/null || true \
    && mkdir -p /usr/share/squid/icons /usr/share/squid/errors \
    && cp -r /tmp/squid-6.12/icons/* /usr/share/squid/icons/ 2>/dev/null || true \
    && cp -r /tmp/squid-6.12/errors/* /usr/share/squid/errors/ 2>/dev/null || true \
    && cd / && rm -rf /tmp/squid* \
    && id proxy || useradd -r -s /usr/sbin/nologin proxy

# Squid resuelve el idioma por el Accept-Language del navegador y no cae de
# 'es-es' a 'es': sin estos alias, los usuarios con el navegador en español de
# España veían un error genérico en lugar de la página de acceso denegado.
RUN set -e;     if [ -d /usr/share/squid/errors/es ]; then         for variant in es-es es-ar es-cl es-co es-pe es-uy es-ve es-bo es-py es-ec; do             [ -e "/usr/share/squid/errors/$variant" ] || ln -s es "/usr/share/squid/errors/$variant";         done;     fi

# Pagina de bloqueo personalizada (deny_info, ver config_generator.py):
# mismo nombre en cada idioma que ya usan las paginas propias de Squid, para
# que elija sola cual mostrar -igual que ya hace con ERR_ACCESS_DENIED-.
RUN mkdir -p /usr/share/squid/errors/es /usr/share/squid/errors/en /usr/share/squid/errors/pt
COPY errors/es/ERR_SQUIDMANAGER_DENIED /usr/share/squid/errors/es/ERR_SQUIDMANAGER_DENIED
COPY errors/en/ERR_SQUIDMANAGER_DENIED /usr/share/squid/errors/en/ERR_SQUIDMANAGER_DENIED
COPY errors/pt/ERR_SQUIDMANAGER_DENIED /usr/share/squid/errors/pt/ERR_SQUIDMANAGER_DENIED

# Rotación diaria de los logs de Squid
COPY squid-logrotate /etc/logrotate.d/squid

# Consolidación mensual de los logs ya archivados (almacenamiento en frío,
# aparte de la rotación diaria de arriba: no toca el archivo activo que lee
# el panel). En /etc/cron.monthly porque run-parts ya ejecuta todo lo que hay
# ahí una vez al mes, sin declarar una entrada de cron propia.
COPY consolidate-monthly-logs.sh /etc/cron.monthly/squidmanager-log-archive
RUN chmod +x /etc/cron.monthly/squidmanager-log-archive

# Indexador de estadisticas del mes consolidado (index.json), usado por el
# modulo de historico del panel. Fuera de cron.monthly a proposito: es una
# libreria que invoca el script de arriba, no una tarea que deba correr sola.
RUN mkdir -p /usr/local/lib/squidmanager
COPY build_monthly_index.py /usr/local/lib/squidmanager/build_monthly_index.py

COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

# Copiar el helper de autenticación personalizado (local + LDAP)
COPY auth_helper.py /usr/lib/squid/squidmanager_auth_helper
RUN chmod +x /usr/lib/squid/squidmanager_auth_helper

# Helper de autenticacion Digest (RFC 2617), solo usuarios locales -ver el
# aviso de ldap.py/squid_config.py sobre por que no soporta LDAP.
COPY digest_auth_helper.py /usr/lib/squid/squidmanager_digest_helper
RUN chmod +x /usr/lib/squid/squidmanager_digest_helper

# Helper de ACL externa: pertenencia a un grupo de LDAP/Active Directory
# (ver ACLs por grupo de AD en Gestion > Grupos).
COPY ldap_group_helper.py /usr/lib/squid/squidmanager_ldap_group_helper
RUN chmod +x /usr/lib/squid/squidmanager_ldap_group_helper

# Helper de ACL externa: listas de bloqueo de dominios grandes (HaGeZi, una
# blocklist subida a mano). Reemplaza la ACL nativa `dstdomain "archivo"`
# -que obliga a Squid a cargar la lista entera en memoria en cada parseo,
# la use o no una regla- por una consulta a un indice SQLite por request
# (ver domain_index_service.py en el backend y este mismo script). Solo usa
# la libreria estandar (sqlite3), no necesita ninguna dependencia nueva.
COPY domain_block_helper.py /usr/lib/squid/squidmanager_domain_helper
RUN chmod +x /usr/lib/squid/squidmanager_domain_helper

# Helper de ACL externa: mensaje fijo (motivo de deny_info por regla, ver
# config_generator.py y este mismo script).
COPY static_message_helper.py /usr/lib/squid/squidmanager_static_message_helper
RUN chmod +x /usr/lib/squid/squidmanager_static_message_helper

# Guardar copia de archivos de config en /opt/squid-defaults/ (el volumen /etc/squid los ocultara)
RUN mkdir -p /opt/squid-defaults && cp /etc/squid/mime.conf /opt/squid-defaults/ 2>/dev/null || true \
    && cp /etc/squid/mime.conf.default /opt/squid-defaults/ 2>/dev/null || true \
    && cp /etc/squid/errorpage.css /opt/squid-defaults/ 2>/dev/null || true \
    && cp /etc/squid/cachemgr.conf /opt/squid-defaults/ 2>/dev/null || true \
    && cp /etc/squid/squid.conf.documented /opt/squid-defaults/ 2>/dev/null || true \
    && cp -r /usr/share/squid/icons /opt/squid-defaults/ 2>/dev/null || true \
    && cp -r /usr/share/squid/errors /opt/squid-defaults/ 2>/dev/null || true \
    && cp /usr/share/squid/mib.txt /opt/squid-defaults/ 2>/dev/null || true

RUN mkdir -p /var/spool/squid /var/log/squid /etc/squid/ssl_cert /var/lib/ssl_crtd
RUN chown -R proxy:proxy /var/spool/squid /var/log/squid /etc/squid/ssl_cert /var/lib/ssl_crtd 2>/dev/null || true
RUN chmod 755 /var/lib/ssl_crtd

# Kerberos/Negotiate: libkrb5 busca /etc/krb5.conf por defecto (KRB5_CONFIG
# lo redirige), independiente de --sysconfdir de Squid. Sin un krb5.conf con
# permitted_enctypes que incluya RC4-HMAC, Ubuntu 24.04 (MIT Kerberos 1.20)
# rechaza el tipo de cifrado mas comun en un AD real con "Bad encryption
# type" y la autenticacion Negotiate falla siempre. El panel escribe
# /etc/squid/krb5.conf -en el volumen que ya comparte con este contenedor-
# cuando se activa Kerberos; esta variable le dice al proceso de Squid donde
# leerlo, sin tocar el /etc/krb5.conf real del contenedor. Comprobado en vivo
# contra un AD real.
ENV KRB5_CONFIG=/etc/squid/krb5.conf

EXPOSE 3128

ENTRYPOINT ["/entrypoint.sh"]