# syntax=docker/dockerfile:1.7
# Build context is services/ui:  docker build -t poraba/ui services/ui
FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm test && npm run build

# Static files + reverse proxy for /api. Runs as a non-root user on port 8080.
FROM nginxinc/nginx-unprivileged:1.29-alpine
ENV ANALYTICS_API_URL=http://analytics-api:8000 \
    PROCESSING_API_URL=http://processing:8000 \
    GRAFANA_URL=http://grafana:3000 \
    NGINX_ENTRYPOINT_LOCAL_RESOLVERS=1
COPY nginx/default.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --retries=3 CMD wget -qO- http://127.0.0.1:8080/healthz || exit 1
