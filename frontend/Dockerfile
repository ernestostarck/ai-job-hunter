FROM node:22-alpine@sha256:1314fb30ec37592d5845e5a160d522c0e680972aa534549940b8d73bde88481a AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build
FROM nginx:alpine@sha256:62ff2089abf5a9ed33bd232895bef5e22f7bb4b200675cec49a5ebc48e3d4ac8
USER root
# Parches de seguridad del sistema base al construir (fase 9: el escaneo de la imagen los exige).
RUN apk upgrade --no-cache
COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
# G-F: trazabilidad del panel (commit visible en /version.json, sin datos sensibles).
ARG AJH_REVISION=dev
ARG AJH_REF=dev
LABEL org.opencontainers.image.revision=$AJH_REVISION org.opencontainers.image.ref.name=$AJH_REF \
      org.opencontainers.image.title="ai-job-hunter-web" io.ai-job-hunter.components="web"
RUN printf '{"revision":"%s","ref":"%s"}\n' "$AJH_REVISION" "$AJH_REF" > /usr/share/nginx/html/version.json
USER nginx
