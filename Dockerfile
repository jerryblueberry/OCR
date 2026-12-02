# AecusCare OCR API — production image for Cloudflare Containers (linux/amd64).
#
# Build/deploy is driven by `wrangler deploy` (see wrangler.jsonc). Local smoke test:
#   docker build --platform linux/amd64 -t aecuscare-ocr .
#   docker run --rm -p 8080:8080 --env-file .env aecuscare-ocr
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8080

# Native deps: Tesseract (+ OSD for orientation), OpenMP (onnxruntime/lightgbm),
# glib + libGL (required by the OpenCV wheel even in headless builds).
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        tesseract-ocr \
        tesseract-ocr-eng \
        tesseract-ocr-osd \
        libgomp1 \
        libglib2.0-0 \
        libgl1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Dependencies first so code changes don't invalidate the pip layer.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
COPY models ./models
COPY data ./data

# Run as non-root. /app/data is writable for the optional corrections log
# (container disk is ephemeral; durable data lives in Postgres).
RUN useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /app/data
USER appuser

EXPOSE 8080

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --workers 1 --proxy-headers --forwarded-allow-ips='*'"]
