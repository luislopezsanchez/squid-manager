FROM node:22-slim@sha256:c88745c2d38bc82ba20d2bdfdb18423b1d2b8968dbcfc6dbae140044ed14b31e AS build

WORKDIR /app
COPY package.json package-lock.json* ./
# npm ci, no npm install: respeta el lockfile al pie de la letra -con
# install, dos builds de la misma etiqueta de git pueden producir bundles
# distintos, que es justo lo que el lockfile existe para evitar. El CI ya
# usa "npm ci" (valida un arbol de dependencias que esta imagen no
# reproducia). El lockfile ya esta copiado arriba, asi que "ci" funciona
# tal cual (auditoria 2026-09-09, hallazgo 06-002).
RUN npm ci
COPY . .
RUN npm run build

FROM nginx:1.27-alpine@sha256:65645c7bb6a0661892a8b03b89d0743208a18dd2f3f17a54ef4b76fb8e2f2a10
COPY --from=build /app/dist /usr/share/nginx/html
# apk upgrade: la base va fijada por digest y no recibe parches de seguridad (CVE-2026-111497 en brotli-libs).
RUN apk upgrade --no-cache && apk add --no-cache openssl
# Auditoria 2026-12-24 (DEP-4): HTTP y HTTPS. nginx.conf es el cuerpo comun; los servidores salen de la plantilla.
COPY nginx.conf /etc/nginx/panel.conf
COPY nginx-servidores.conf.template /etc/nginx/templates/default.conf.template
COPY 10-panel-tls.sh /docker-entrypoint.d/10-panel-tls.sh
# chmod aparte: algunos constructores ignoran COPY --chmod, y el entrypoint de nginx salta en silencio los scripts
# no ejecutables (sin certificado, nginx no arranca).
RUN chmod 755 /docker-entrypoint.d/10-panel-tls.sh
ENV WEB_TLS_PORT=3443 WEB_HTTP_REDIRECT=0 PANEL_HSTS=0 PANEL_PROXY_CONFIABLE=127.0.0.1/32
EXPOSE 80 443
CMD ["nginx", "-g", "daemon off;"]