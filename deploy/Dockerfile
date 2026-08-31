# One image for hosting: the API serving the built web client, and the worker.
# Build from the repo root: docker build -f deploy/Dockerfile .
# Keep the second stage in step with backend/Dockerfile, which is the development image.

FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim

# git: the worker clones and reads candidate repos. ffmpeg: the API converts recorded answers.
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg git && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1 \
    PATH="/srv/.venv/bin:$PATH"

WORKDIR /srv
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --locked --no-dev

ENV TREE_SITTER_LANGUAGE_PACK_CACHE_DIR=/srv/grammars
RUN python -c "from tree_sitter_language_pack import PackConfig, pack_with_config; \
    pack_with_config(PackConfig()).prefetch(['python', 'javascript', 'typescript', 'tsx'])" \
    && rm -rf /srv/grammars/*/*/bundles && chmod -R a+rX /srv/grammars

COPY backend/alembic.ini ./
COPY backend/alembic ./alembic
COPY backend/app ./app
COPY --from=web /web/dist ./web
ENV WEB_DIST=/srv/web

RUN useradd --system --no-create-home app
USER app

EXPOSE 8000
# Hosts set PORT; locally it is 8000. The worker overrides this command.
CMD ["sh", "-c", "exec uvicorn --factory app.main:create_app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
