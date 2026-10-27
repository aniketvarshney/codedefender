FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Install dependencies separately to improve Docker build caching.
COPY requirements.txt /app/requirements.txt

RUN python -m pip install --upgrade pip \
    && python -m pip install -r /app/requirements.txt \
    && useradd --create-home --uid 10001 appuser

# Copy application source and migration configuration.
# Secrets and local virtual environments are excluded by .dockerignore.
COPY --chown=appuser:appuser . /app

USER appuser

EXPOSE 8000

# Docker-level liveness probe.
HEALTHCHECK --interval=30s \
    --timeout=3s \
    --start-period=20s \
    --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=2).read()" || exit 1

CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]