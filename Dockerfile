# ChainTrace DFIR API (FastAPI). Build: docker build -t chaintrace-api .
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000

WORKDIR /app

COPY requirements-api.txt .
RUN pip install --no-cache-dir -r requirements-api.txt

COPY backend/ backend/
COPY scripts/fetch_datasets.py scripts/fetch_datasets.py
COPY data/entities/known_entities.json data/entities/known_entities.json
COPY data/samples/ data/samples/

# Pull the public MEW + forta darklists into the image (set to 0 to skip).
ARG FETCH_DATASETS=1
RUN if [ "$FETCH_DATASETS" = "1" ]; then python scripts/fetch_datasets.py; fi

RUN useradd --create-home --uid 10001 app && mkdir -p data && chown -R app:app /app
USER app

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD python -c "import urllib.request,os; urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/api/health')"

# ETHERSCAN_API_KEY and CHAINTRACE_CORS_ORIGINS are supplied at runtime, never baked in.
CMD ["sh", "-c", "uvicorn backend.api:app --host 0.0.0.0 --port ${PORT}"]
