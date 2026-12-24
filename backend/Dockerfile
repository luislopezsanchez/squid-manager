FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

WORKDIR /app

# Instalar dependencias del sistema
#
# git: hace falta para que update_service.py sepa que commit/rama tiene
# desplegados (mismo mecanismo que instalacion nativa, `git rev-parse HEAD` /
# `git branch --show-current` sobre el propio repo, que en Docker esta
# montado en el mismo path que en el host -ver docker-compose.yml-). Sin
# esto, la comprobacion de actualizaciones nunca detecta ninguna: el commit
# local queda vacio y la comparacion contra GitHub nunca puede ser distinta.
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    apache2-utils \
    libarchive-tools \
    curl \
    ca-certificates \
    gnupg \
    gosu \
    git \
    && rm -rf /var/lib/apt/lists/*

# Cliente de Docker y plugin de Compose.
#
# El backend recrea el contenedor de Squid cuando cambia el puerto de escucha,
# y lo hace invocando `docker compose up -d squid` contra el socket del host
# (en realidad contra docker-socket-proxy, ver docker-compose.yml: DOCKER_HOST
# apunta ahi y ni el CLI ni el SDK necesitan saberlo). Se usa Compose y no el
# SDK a propósito: así la recreación aplica el docker-compose.yml completo y
# no solo los campos que el código recuerde copiar, que era como se perdían
# opciones en silencio.
RUN install -m 0755 -d /etc/apt/keyrings \
    && curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc \
    && chmod a+r /etc/apt/keyrings/docker.asc \
    && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
       > /etc/apt/sources.list.d/docker.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends docker-ce-cli docker-compose-plugin \
    && rm -rf /var/lib/apt/lists/*

# Usuario sin privilegios para correr la aplicación. Mismo uid/gid 13 que usa
# Squid en su propia imagen (squid/Dockerfile) y que install-nativo.sh fija
# para el usuario 'proxy' del sistema: los archivos que este backend escribe
# en los volúmenes compartidos (squid_passwd, squid_digest, el keytab de
# Kerberos...) tienen que quedar legibles por Squid sin depender de que este
# proceso pueda hacer chown a un uid distinto del propio -algo que ya no va a
# poder, precisamente por dejar de ser root.
# El grupo 'proxy' (gid 13) ya viene de fábrica en python:3.12-slim
# (paquete base-passwd de Debian) con ese mismo gid: no hace falta crearlo,
# alcanza con sumar el usuario nuevo a él.
# El proyecto montado desde el host pertenece a otro usuario que el del backend: sin esto git se
# niega a leerlo («detected dubious ownership») y el commit y la rama desplegados salen vacíos,
# con lo que nunca se detecta una actualización. Solo lee; no escribe en el repo.
RUN git config --system --add safe.directory '*'

RUN useradd -u 999 -g proxy -m -d /home/squidmgr -s /usr/sbin/nologin squidmgr
# El CLI `docker` escribe su config (~/.docker/config.json) al primer uso;
# sin un HOME real y escribible, esa escritura falla y con ella cualquier
# `docker compose ...` lanzado por el backend.
ENV HOME=/home/squidmgr

# Copiar requirements e instalar dependencias Python
# requirements.lock: todas las dependencias, transitivas incluidas, con sus hashes (auditoria 2026-12-24, SUP-3).
# Se regenera con: pip-compile --generate-hashes --allow-unsafe --strip-extras -o requirements.lock requirements.txt
COPY requirements.lock .
RUN pip install --no-cache-dir --require-hashes -r requirements.lock

# Copiar código
COPY . .
RUN chmod +x entrypoint.sh

# Exponer puerto de la API
EXPOSE 8000

# El contenedor arranca como root (necesario para el chown de arranque en
# entrypoint.sh) y baja privilegios a 'squidmgr' antes de ejecutar uvicorn.
# Sin --reload: en producción reinicia el proceso ante cualquier escritura en
# el código, corta las peticiones en curso y vacía el estado en memoria.
# Para desarrollo, examples/docker-compose.override.yml lo vuelve a activar.
ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
