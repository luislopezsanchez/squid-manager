# Auditoria 2026-12-24, DEP-8: dos etapas. Los compiladores solo existen en la de construccion; la imagen final no
# lleva gcc, cabeceras, gnupg ni el CLI de Docker (el backend ya no lanza `docker compose`: desde DEP-3 habla con el
# socket-proxy por la API y el puerto lo cambia el servicio de actualizacion).
FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76 AS deps

RUN apt-get update && apt-get install -y --no-install-recommends gcc libpq-dev \
    && rm -rf /var/lib/apt/lists/*
# requirements.lock: todas las dependencias, transitivas incluidas, con sus hashes (auditoria 2026-12-24, SUP-3).
# Se regenera con: pip-compile --generate-hashes --allow-unsafe --strip-extras -o requirements.lock requirements.txt
COPY requirements.lock /tmp/requirements.lock
RUN pip install --no-cache-dir --require-hashes --prefix=/install -r /tmp/requirements.lock


FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

WORKDIR /app

# git: update_service.py lee el commit y la rama desplegados (`git rev-parse HEAD`, `git branch --show-current`)
# del propio repo, montado en el mismo path que en el host. apache2-utils: htpasswd. libarchive-tools: bsdtar.
# curl: lo usan el E2E y quien diagnostica (`docker exec squidmgr-backend curl .../health`). gosu: bajar a squidmgr.
RUN apt-get update && apt-get install -y --no-install-recommends \
    apache2-utils \
    libarchive-tools \
    curl \
    ca-certificates \
    gosu \
    git \
    && rm -rf /var/lib/apt/lists/*

COPY --from=deps /install /usr/local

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
# safe.directory ya no es '*' para todo el sistema (DEP-8): entrypoint.sh autoriza solo PROJECT_DIR.
RUN useradd -u 999 -g proxy -m -d /home/squidmgr -s /usr/sbin/nologin squidmgr
ENV HOME=/home/squidmgr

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
