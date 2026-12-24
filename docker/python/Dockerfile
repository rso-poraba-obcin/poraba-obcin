# syntax=docker/dockerfile:1.7
# One Dockerfile for every Python microservice.
#
#   target `base`     shared base image: Python, uv, tini, non-root user, venv with
#                     poraba-common + deps, migration-aware entrypoint, HEALTHCHECK.
#   target `service`  base + one service (selected with --build-arg SVC=... PKG=...).
#
# BuildKit builds `base` once and reuses it for every service (same cache key).
#
#   docker build -f docker/python/Dockerfile --target base -t poraba/python-base .
#   docker build -f docker/python/Dockerfile --target service \
#       --build-arg SVC=processing --build-arg PKG=processing -t poraba/processing .
#
# A service that needs extra OS packages adds them in its own stage: FROM base AS <svc>.

ARG PYTHON_VERSION=3.13
FROM ghcr.io/astral-sh/uv:0.13 AS uv

# --------------------------------------------------------------------------- base
FROM python:${PYTHON_VERSION}-slim-bookworm AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    VIRTUAL_ENV=/opt/venv \
    PATH=/opt/venv/bin:$PATH \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_CACHE_DIR=/tmp/uv-cache \
    HTTP_PORT=8000

# The own DNS resolver of gRPC needs 3 seconds to find a Service by its short name.
ENV GRPC_DNS_RESOLVER=native

COPY --from=uv /uv /usr/local/bin/uv

RUN apt-get update \
 && apt-get install -y --no-install-recommends tini \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid app --home-dir /home/app --create-home app \
 && mkdir -p /opt/venv /src \
 && chown -R app:app /opt/venv /src

USER app
WORKDIR /src
RUN uv venv /opt/venv

# Shared library: dependencies first (cached), then source.
COPY --chown=app:app libs/common/pyproject.toml /src/libs/common/
RUN --mount=type=cache,target=/tmp/uv-cache,uid=10001,gid=10001 \
    mkdir -p /src/libs/common/src/poraba_common \
 && touch /src/libs/common/src/poraba_common/__init__.py \
 && uv pip install -e /src/libs/common
COPY --chown=app:app libs/common /src/libs/common

COPY --chmod=755 docker/python/entrypoint.sh /usr/local/bin/entrypoint.sh

EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=3 CMD ["poraba-healthcheck"]
ENTRYPOINT ["tini", "--", "entrypoint.sh"]

# --------------------------------------------------------------------------- service
FROM base AS service

ARG SVC
ARG PKG
RUN test -n "$SVC" && test -n "$PKG" || (echo "build-arg SVC and PKG are required" && exit 1)

# Service dependencies first (cached layer), then source.
COPY --chown=app:app services/${SVC}/pyproject.toml /src/services/${SVC}/
RUN --mount=type=cache,target=/tmp/uv-cache,uid=10001,gid=10001 \
    mkdir -p /src/services/${SVC}/src/${PKG} \
 && touch /src/services/${SVC}/src/${PKG}/__init__.py \
 && uv pip install --no-sources -e /src/libs/common -e /src/services/${SVC}
COPY --chown=app:app services/${SVC} /src/services/${SVC}

WORKDIR /src/services/${SVC}
ENV SERVICE_NAME=${SVC} \
    SERVICE_PACKAGE=${PKG}
