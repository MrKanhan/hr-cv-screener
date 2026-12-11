# HR CV Screener - container image (published to ghcr.io/mrkanhan/hr-cv-screener)
#
#   docker run -d --name hr-cv-screener -p 5000:5000 \
#     -v hrcv-data:/app/data -v hrcv-uploads:/app/uploads -v hrcv-models:/app/models/versions \
#     -e ADMIN_PASSWORD=change-me -e OPENROUTER_API_KEY=sk-or-v1-... \
#     ghcr.io/mrkanhan/hr-cv-screener:latest
#
# Everything the app needs at runtime is inside the image: Tesseract (eng, ara, Arabic script), the shipped local
# ranker (models/default) and the multilingual embedding model, so the local model works offline.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        tesseract-ocr tesseract-ocr-eng tesseract-ocr-ara tesseract-ocr-script-arab libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/* \
    # one tessdata folder with eng, ara and the generic Arabic-script model (used for Kurdish Sorani)
    # (the script model's folder differs between Debian releases, so look for it)
    && td="$(dirname "$(find /usr/share/tesseract-ocr -name eng.traineddata | head -n 1)")" \
    && ar="$(find /usr/share/tesseract-ocr /usr/share/tessdata -name Arabic.traineddata 2>/dev/null | head -n 1)" \
    && { test -n "$ar" || { echo "Arabic.traineddata not found" >&2; exit 1; }; } \
    && if [ "$ar" != "$td/Arabic.traineddata" ]; then cp "$ar" "$td/Arabic.traineddata"; fi \
    && ln -s "$td" /opt/tessdata \
    && ls "$td"

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# bake the multilingual embedding model into the image (models/cache), then never touch the network for it again
RUN python manage.py download-models \
    && useradd --create-home --uid 1000 hrcv \
    && mkdir -p /app/data /app/uploads /app/models/versions \
    && chown -R hrcv:hrcv /app

ENV HOST=0.0.0.0 \
    PORT=5000 \
    DATA_DIR=/app/data \
    UPLOAD_DIR=/app/uploads \
    ENV_FILE=/app/data/.env \
    TESSDATA_PREFIX=/opt/tessdata \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1

USER hrcv
VOLUME ["/app/data", "/app/uploads", "/app/models/versions"]
EXPOSE 5000

HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/login' % os.environ.get('PORT', '5000'), timeout=4)"

CMD ["python", "run.py"]
