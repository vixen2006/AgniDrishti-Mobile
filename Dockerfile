# AgniDrishti - National Thermal Source Intelligence (SIH 2026, PS SIH26162)
#
#   docker build -t agnidrishti .
#   docker run --rm -p 8000:8000 -v "$PWD/data:/app/data" agnidrishti
#
# The image ships code only. The registry, model and live snapshot live in
# ./data (mounted at /app/data); build them with scripts/run_pipeline.py or
# copy the pre-built data/processed folder from the team package.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# runtime deps first so the layer is cached across code changes
COPY requirements.txt requirements-pipeline.txt ./
# the image keeps the full pipeline (shap/shapely); the lean requirements.txt
# exists so the Vercel function stays under its bundle limit
RUN pip install --no-cache-dir -r requirements-pipeline.txt

COPY pipeline/ ./pipeline/
COPY server/ ./server/
COPY scripts/ ./scripts/
COPY README.md TEAM_SETUP.md SECURITY.md ./

# data/ is a volume; create the mount point (and the chips dir the app mounts) so
# the container also starts with an empty host folder
RUN mkdir -p /app/data/processed/chips /app/data/raw \
    && useradd --uid 10001 --create-home --shell /usr/sbin/nologin agni \
    && chown -R agni:agni /app
USER agni

VOLUME ["/app/data"]
EXPOSE 8000

# python-only healthcheck (no curl in the slim image)
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/stats', timeout=4).status == 200 else 1)"

CMD ["uvicorn", "server.app:app", "--host", "0.0.0.0", "--port", "8000"]
