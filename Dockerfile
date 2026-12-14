# CPU-only image, Python 3.12 (>= 3.11 as required; no GPU/CUDA dependency). (CONSTR_63)
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    CACHE_DIR=/tmp/satcd-cache

# Non-root runtime user (CONSTR_64 / container hardening).
RUN groupadd --system app && useradd --system --gid app --home-dir /app --create-home app

WORKDIR /app

# Install dependencies first for layer caching. rasterio wheels bundle GDAL, so no apt
# geospatial packages are required.
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir --requirement requirements.txt

# Application code, schemas, bundled fixtures and the static viewer.
COPY --chown=app:app app ./app
COPY --chown=app:app viewer ./viewer
COPY --chown=app:app schemas ./schemas
COPY --chown=app:app data ./data
COPY --chown=app:app sites ./sites
# Bundled, evidence-backed development outputs provide an offline viewer fallback.
COPY --chown=app:app outputs ./outputs

USER app
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"]

CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-server-header"]
