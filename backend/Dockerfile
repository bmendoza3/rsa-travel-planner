FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_LINK_MODE=copy PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY alembic.ini ./
COPY migrations ./migrations
COPY src ./src
RUN uv sync --frozen --no-dev
RUN useradd --system --create-home app && mkdir -p /data/storage && chown -R app /data /app
USER app
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && python -m travel.seed && exec uvicorn --factory travel.main:create_app --host 0.0.0.0 --port 8000"]
