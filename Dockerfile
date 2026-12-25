FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY convox convox
USER nobody
EXPOSE 8000
CMD [".venv/bin/uvicorn", "convox.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
