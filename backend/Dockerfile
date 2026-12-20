# syntax=docker/dockerfile:1.7
FROM python:3.12-slim AS build
RUN pip install --no-cache-dir uv==0.11.32
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --extra ml --no-install-project
COPY src ./src
COPY alembic.ini ./
COPY migrations ./migrations
COPY bin ./bin
RUN uv sync --locked --no-dev --extra ml

FROM python:3.12-slim
RUN useradd --create-home --uid 10001 nexops
WORKDIR /app
COPY --from=build --chown=nexops:nexops /app /app
# Named volumes mounted here inherit this ownership, so the non-root user can write uploads.
RUN mkdir -p /app/var/storage /app/var/models && chown -R nexops:nexops /app/var
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
USER nexops
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/v1/health')"
CMD ["uvicorn", "nexops.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
