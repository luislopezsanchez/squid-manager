FROM node:20.18-slim AS build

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

FROM nginx:1.27-alpine
COPY --from=build /app/dist /usr/share/nginx/html
RUN apk add --no-cache openssl
# Auditoria 2026-12-24 (DEP-4): HTTP y HTTPS. nginx.conf es el cuerpo comun; los servidores salen de la plantilla.
COPY nginx.conf /etc/nginx/panel.conf
COPY nginx-servidores.conf.template /etc/nginx/templates/default.conf.template
COPY --chmod=755 10-panel-tls.sh /docker-entrypoint.d/10-panel-tls.sh
ENV WEB_TLS_PORT=3443 WEB_HTTP_REDIRECT=0 PANEL_HSTS=0
EXPOSE 80 443
CMD ["nginx", "-g", "daemon off;"]