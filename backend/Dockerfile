# Build context is the repo root (see infra/docker-compose.yml): needs backend/ and ml/.
FROM python:3.12-slim

# Java runtime for VnCoreNLP (word segmentation, report 5.2.5).
RUN apt-get update \
    && apt-get install -y --no-install-recommends default-jre-headless \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.13.8 /uv /bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    VNCORENLP_DIR=/opt/vncorenlp \
    PYTHONPATH=/app/backend \
    PATH="/app/backend/.venv/bin:$PATH"

# Shared ML package (installed editable from ../ml, same layout as the repo).
COPY ml/pyproject.toml /app/ml/pyproject.toml
COPY ml/aspectra_ml /app/ml/aspectra_ml

WORKDIR /app/backend

# Install dependencies first (cached unless pyproject/uv.lock or ml/ change). --no-cache: uv's
# download cache would otherwise stay in the image (1.1 GB with PyTorch).
COPY backend/pyproject.toml backend/uv.lock backend/.python-version ./
RUN uv sync --frozen --no-dev --no-install-project --no-cache

# VnCoreNLP 1.2, pinned commit + SHA-256 (aspectra_ml/preprocess/fetch_vncorenlp.py).
RUN python -m aspectra_ml.preprocess.fetch_vncorenlp /opt/vncorenlp

COPY backend/alembic.ini backend/docker-entrypoint.sh ./
COPY backend/alembic ./alembic
COPY backend/app ./app
COPY backend/scripts ./scripts

RUN useradd --create-home --uid 1000 app
USER app

EXPOSE 8000
ENTRYPOINT ["./docker-entrypoint.sh"]
# One worker: the batch runs inside the API process (decision 30/11/2026).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
