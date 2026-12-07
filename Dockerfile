# Build from the repo root:  docker build -t plutos:local .
# One image for both services: `python -m plutos run` (worker) and `python -m plutos web`.

# 1) The frontend: static files, served later by the Python process
FROM node:25-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund
COPY web ./
RUN npm run build

# 2) The Python environment
FROM python:3.15-slim AS builder
COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=0
WORKDIR /app

# Dependencies only (cached as long as pyproject.toml and uv.lock don't change)
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

# Source code
COPY src src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable

FROM python:3.15-slim
ARG APP_VERSION=dev
# pg_dump for the daily backup; it must not be older than the postgres service (17).
RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client \
    && rm -rf /var/lib/apt/lists/* \
    && pg_dump --version | grep -Eq ' (1[7-9]|[2-9][0-9])\.' \
    && useradd --create-home --uid 1000 app \
    && mkdir /data \
    && chown app:app /data
COPY --from=builder /app/.venv /app/.venv
COPY --from=web /web/dist /opt/plutos/web
# Small data files that ship with plutos (the listing override list)
COPY config /opt/plutos/config
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 APP_VERSION=${APP_VERSION} \
    PLUTOS_DATA_DIR=/data PLUTOS_WEB_DIR=/opt/plutos/web
USER app
WORKDIR /home/app
# The secrets file and the backups live here; mount a volume or a host directory.
VOLUME /data
CMD ["python", "-m", "plutos", "run"]
