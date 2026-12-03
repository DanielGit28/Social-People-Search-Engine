# One image for every backend process (api, workers, seed); compose picks the command.
FROM python:3.12-slim AS base
COPY --from=ghcr.io/astral-sh/uv:0.9.5 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH"

# Run as a non-root user, and build as that user too: a final `chown -R` would copy the
# whole venv + model into one more layer (it doubled the image to 3.75 GB).
RUN useradd --create-home --uid 1000 app && mkdir /app && chown app /app
WORKDIR /app
USER app

# Dependencies first (cached layer), then workspace sources.
COPY --chown=app pyproject.toml uv.lock ./
COPY --chown=app packages/core/pyproject.toml packages/core/
COPY --chown=app services/api/pyproject.toml services/api/
COPY --chown=app services/workers/pyproject.toml services/workers/
COPY --chown=app seed/pyproject.toml seed/
RUN uv sync --frozen --no-dev --no-install-workspace --no-cache

# S1: bake the embedding model into the image, so containers never download it at runtime.
# Before the sources: a code change must not re-download and re-push the model layer.
ARG EMBEDDING_MODEL=minishlab/potion-multilingual-128M
ENV FASTEMBED_CACHE_PATH=/app/models HF_HUB_DISABLE_TELEMETRY=1
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('${EMBEDDING_MODEL}')"

COPY --chown=app packages packages
COPY --chown=app services services
COPY --chown=app seed seed
RUN uv sync --frozen --no-dev --no-cache

EXPOSE 8000
CMD ["uvicorn", "--factory", "api.main:build", "--host", "0.0.0.0", "--port", "8000"]
