# One image for every backend process (api, workers, seed); compose picks the command.
FROM python:3.12-slim AS base
COPY --from=ghcr.io/astral-sh/uv:0.9.5 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH"
WORKDIR /app

# Dependencies first (cached layer), then workspace sources.
COPY pyproject.toml uv.lock ./
COPY packages/core/pyproject.toml packages/core/
COPY services/api/pyproject.toml services/api/
COPY services/workers/pyproject.toml services/workers/
COPY seed/pyproject.toml seed/
RUN uv sync --frozen --no-dev --no-install-workspace

COPY packages packages
COPY services services
COPY seed seed
RUN uv sync --frozen --no-dev

# S1: bake the embedding model into the image, so containers never download it at runtime.
ARG EMBEDDING_MODEL=minishlab/potion-multilingual-128M
ENV FASTEMBED_CACHE_PATH=/app/models HF_HUB_DISABLE_TELEMETRY=1
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('${EMBEDDING_MODEL}')"

RUN useradd --create-home --uid 1000 app && chown -R app /app
USER app
EXPOSE 8000
CMD ["uvicorn", "--factory", "api.main:build", "--host", "0.0.0.0", "--port", "8000"]
