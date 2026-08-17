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
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev

# The parsers are separate downloads. Fetching them here lets the worker parse offline.
ENV TREE_SITTER_LANGUAGE_PACK_CACHE_DIR=/srv/grammars
RUN python -c "from tree_sitter_language_pack import PackConfig, pack_with_config; \
    pack_with_config(PackConfig()).prefetch(['python', 'javascript', 'typescript', 'tsx'])" \
    && rm -rf /srv/grammars/*/*/bundles && chmod -R a+rX /srv/grammars

COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app

RUN useradd --system --no-create-home app
USER app

EXPOSE 8000
CMD ["uvicorn", "--factory", "app.main:create_app", "--host", "0.0.0.0", "--port", "8000"]
