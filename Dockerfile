# syntax=docker/dockerfile:1
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.13-slim AS base
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 STUDIOVOICE_DATA_DIR=/data STUDIOVOICE_MODEL_DIR=/app/models
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libgomp1 ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt tools/fetch_models.py /tmp/build/
RUN pip install -r /tmp/build/requirements.txt && python /tmp/build/fetch_models.py
COPY studiovoice ./studiovoice
COPY assets ./assets
COPY samples ./samples
COPY tools ./tools
RUN useradd --uid 10001 --create-home studio && mkdir -p /data && chown studio /data
USER studio

FROM base AS api
COPY --from=web /web/dist ./web/dist
EXPOSE 8080
CMD ["sh", "-c", "exec uvicorn studiovoice.api.app:app --host 0.0.0.0 --port ${PORT:-8080} --proxy-headers --forwarded-allow-ips='*' --no-server-header"]

FROM base AS worker
USER root
RUN apt-get update && apt-get install -y --no-install-recommends libx11-6 libxrender1 libxxf86vm1 libxfixes3 libxi6 libxkbcommon0 libsm6 libice6 libgl1 libegl1 && rm -rf /var/lib/apt/lists/*
COPY requirements-worker.txt requirements.txt ./
RUN pip install -r requirements-worker.txt
USER studio
RUN python -c "import bpy; print('Blender', bpy.app.version_string)"
CMD ["python", "-m", "studiovoice.worker"]
