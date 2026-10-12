FROM ghcr.io/astral-sh/uv:python3.11-bookworm
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY apps/api ./apps/api
COPY packages/ml ./packages/ml
RUN uv sync --locked --no-dev
ENV PATH="/app/.venv/bin:${PATH}"
