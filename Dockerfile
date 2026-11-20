# One image for all Saakshi services; SERVICE env var picks the app (see saakshi/entrypoint.py).
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY pyproject.toml ./
COPY saakshi ./saakshi
COPY demo ./demo
COPY evals ./evals
COPY infra/schema.sql ./infra/schema.sql
RUN pip install ".[agents,cloud]"

RUN useradd --create-home appuser && mkdir -p /app/.data && chown appuser /app/.data
USER appuser

ENV PORT=8080 SCHEMA_SQL=/app/infra/schema.sql
CMD ["python", "-m", "saakshi.entrypoint"]
