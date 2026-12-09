FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_LINK_MODE=copy PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev
RUN useradd --system --create-home app && mkdir -p /data && chown -R app /data /app
USER app
ENV MOCK_DB_PATH=/data/bookings.sqlite3
EXPOSE 4010
CMD ["uvicorn", "mock_provider.main:app", "--host", "0.0.0.0", "--port", "4010"]
