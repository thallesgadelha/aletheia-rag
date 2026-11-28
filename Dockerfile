# syntax=docker/dockerfile:1

# ---------- build: resolve dependencies with uv into /app/.venv
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS builder
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0
WORKDIR /app

# Dependencies first, so this layer is cached until uv.lock changes.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-install-project --no-dev

COPY pyproject.toml uv.lock README.md LICENSE alembic.ini ./
COPY app ./app
# --reinstall-package: uv's cache keys a local project on pyproject.toml only, so without it a
# code change under app/ could ship a stale wheel from the build cache.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable --reinstall-package aletheia-rag

# ---------- runtime: no uv, no compilers, non-root
FROM python:3.12-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    # The code in /app is not writable by the app user (on purpose); model downloads and
    # library caches go to the models volume instead of $HOME/.cache.
    HF_HOME=/var/lib/aletheia/models/.hf \
    XDG_CACHE_HOME=/var/lib/aletheia/models/.cache
RUN groupadd --system app && useradd --system --gid app --home /app app \
    && mkdir -p /var/lib/aletheia/blobs /var/lib/aletheia/models \
    && chown -R app:app /var/lib/aletheia
WORKDIR /app
COPY --from=builder --chown=app:app /app /app
USER app
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(urllib.request.urlopen('http://127.0.0.1:8000/health/live').status != 200)"]
CMD ["uvicorn", "aletheia.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
