# syntax=docker/dockerfile:1.7
# ---------------------------------------------------------------------------
# SQL 核验运维台 / SQLFluff Ops Console — multi-arch image
#
# Supported target platforms: linux/amd64, linux/arm64.
# Base images are Debian bookworm (glibc), NOT Alpine/musl. Tailwind CSS v4
# (`@tailwindcss/oxide`) and Rollup ship prebuilt native binaries; on musl the
# frontend build either breaks or tries to compile from source. bookworm-slim
# is also the supported platform for every pinned Python wheel (cp312
# manylinux2014 aarch64/x86_64).
#
# Stages:
#   wheelhouse      optional local wheelhouse, bind-mounted (never in image)
#   web             frontend build; runs on BUILDPLATFORM (no QEMU)
#   runtime-base    Python deps, non-root user, healthcheck, CMD
#   runtime-prebuilt  air-gapped target: uses a prebuilt frontend/dist
#   runtime         default target: builds the SPA with pnpm inside Docker
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Optional offline wheelhouse. Dockerfile COPY requires an existing path, hence
# deploy/offline/wheelhouse/.gitkeep. Wheels are bind-mounted into the pip RUN
# and never committed to an image layer.
# ---------------------------------------------------------------------------
FROM scratch AS wheelhouse
ARG WHEELHOUSE=deploy/offline/wheelhouse
COPY ${WHEELHOUSE}/ /wheels/

# ---------------------------------------------------------------------------
# Frontend build
# `--platform=$BUILDPLATFORM` is deliberate: the compiled SPA is
# architecture-independent, so build it once on the build host's native arch.
# This avoids running Node/Vite under QEMU on amd64 -> arm64 cross builds.
# ---------------------------------------------------------------------------
FROM --platform=$BUILDPLATFORM node:22-bookworm-slim AS web

ARG PNPM_VERSION=10

ENV CI=true \
    COREPACK_ENABLE_DOWNLOAD_PROMPT=0 \
    npm_config_audit=false \
    npm_config_fund=false

WORKDIR /web

# pnpm is the primary package manager (pnpm-lock.yaml). The npm/package-lock
# fallback keeps the image buildable if the frontend stream ships npm locks.
RUN corepack enable && corepack prepare "pnpm@${PNPM_VERSION}" --activate

COPY frontend/package.json \
     frontend/pnpm-lock.yaml* \
     frontend/pnpm-lock.json* \
     frontend/package-lock.json* \
     ./

RUN --mount=type=cache,id=pnpm-store,target=/root/.local/share/pnpm/store \
    --mount=type=cache,id=npm-cache,target=/root/.npm \
    set -eux; \
    if [ -f pnpm-lock.yaml ]; then \
        pnpm install --frozen-lockfile; \
    elif [ -f package-lock.json ]; then \
        npm ci; \
    else \
        pnpm install --no-frozen-lockfile; \
    fi

COPY frontend/ ./

RUN set -eux; \
    pnpm run build; \
    test -f dist/index.html

# ---------------------------------------------------------------------------
# Runtime base (shared by the default and air-gapped targets)
# ---------------------------------------------------------------------------
FROM python:3.12-slim-bookworm AS runtime-base

# Multi-arch by construction: this base image is published for linux/amd64 and
# linux/arm64; build with `docker buildx build --platform linux/arm64` (or the
# default host platform) and pin the digest for release builds.
LABEL org.opencontainers.image.title="sqlfluff-ops-console" \
      org.opencontainers.image.description="Read-only SQLFluff operations console (linux/amd64, linux/arm64)"

# PIP_NO_INDEX=1 + WHEELHOUSE=deploy/offline/wheelhouse build offline from the
# wheelhouse only; defaults keep a normal online build working.
ARG PIP_NO_INDEX=0
ARG WHEELHOUSE=deploy/offline/wheelhouse

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=UTC \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    HOME=/tmp \
    TMPDIR=/tmp \
    OPS_DATA_DIR=/data \
    OPS_STATIC_DIR=/app/static \
    OPS_PORT=8080

# python:*-slim-bookworm already ships CA certificates; only install them if a
# hardened/mirrored base removed them. This conditional keeps `--network=none`
# offline builds possible.
RUN set -eux; \
    if [ ! -f /etc/ssl/certs/ca-certificates.crt ]; then \
        apt-get update; \
        apt-get install -y --no-install-recommends ca-certificates; \
        rm -rf /var/lib/apt/lists/*; \
    fi

WORKDIR /app

# Dependencies first for layer caching. Every dependency must resolve to a
# wheel (cp312 manylinux aarch64/x86_64); there is no compiler in this image.
COPY backend/requirements.txt /tmp/requirements.txt

RUN --mount=type=bind,from=wheelhouse,source=/wheels,target=/wheels,ro \
    set -eux; \
    if [ "${PIP_NO_INDEX}" = "1" ] || [ "${PIP_NO_INDEX}" = "true" ]; then \
        python -m pip install --no-index --find-links=/wheels \
            --only-binary=:all: -r /tmp/requirements.txt; \
    else \
        python -m pip install --find-links=/wheels \
            --only-binary=:all: -r /tmp/requirements.txt; \
    fi

# Non-root runtime identity. uid/gid 10001 is mirrored by docker-compose.
RUN set -eux; \
    groupadd --gid 10001 ops; \
    useradd --uid 10001 --gid ops --home-dir /app --no-create-home \
        --shell /usr/sbin/nologin ops; \
    mkdir -p /app/static /data; \
    chown -R ops:ops /app /data

COPY --chown=10001:10001 backend/ /app/

USER ops

EXPOSE 8080
STOPSIGNAL SIGTERM

# Python stdlib only: no curl/wget in the runtime image.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import sys,urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/ops-api/v1/healthz', timeout=3).status == 200 else 1)"

# --proxy-headers trusts FORWARDED_ALLOW_IPS (set to the ingress CIDR).
# --no-server-header removes the Uvicorn version banner. One worker only:
# pollers assume a single process (see architecture spec I11).
CMD ["python", "-m", "uvicorn", "app.main:app", \
     "--host", "0.0.0.0", "--port", "8080", \
     "--workers", "1", "--no-server-header", "--proxy-headers"]

# ---------------------------------------------------------------------------
# Air-gapped target: skips the Node stage entirely and copies a frontend/dist
# built on a connected host. Build with:
#   --target runtime-prebuilt --build-arg PIP_NO_INDEX=1 \
#   --build-arg WHEELHOUSE=deploy/offline/wheelhouse
# ---------------------------------------------------------------------------
FROM runtime-base AS runtime-prebuilt
COPY --chown=10001:10001 frontend/dist/ /app/static/

# ---------------------------------------------------------------------------
# Default target (must stay last): builds the SPA from source.
# ---------------------------------------------------------------------------
FROM runtime-base AS runtime
COPY --from=web --chown=10001:10001 /web/dist/ /app/static/
