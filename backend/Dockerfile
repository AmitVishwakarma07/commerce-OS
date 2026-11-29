FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

RUN groupadd --system commerceos \
    && useradd --system --gid commerceos --home-dir /app commerceos

COPY pyproject.toml README.md alembic.ini ./
COPY backend ./backend

ARG COMMERCEOS_DOCKER_ENABLE_AI=false
RUN if [ "$COMMERCEOS_DOCKER_ENABLE_AI" = "true" ]; then \
        pip install --no-cache-dir ".[ai]"; \
    else \
        pip install --no-cache-dir .; \
    fi

USER commerceos
EXPOSE 8000

CMD ["uvicorn", "commerceos.main:app", "--host", "0.0.0.0", "--port", "8000"]
