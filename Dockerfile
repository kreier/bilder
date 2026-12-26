# syntax=docker/dockerfile:1

FROM node:22-alpine AS frontend-builder

WORKDIR /build/frontend

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./

ARG VITE_BASE_PATH=/bilder/
ENV VITE_BASE_PATH=${VITE_BASE_PATH}

RUN npm run build


FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    BILDER_DATABASE=/data/db/bilder.db \
    BILDER_CATALOG_DATABASE=/data/db/catalog.db \
    BILDER_BASE_PATH=/bilder \
    BILDER_STATIC_DIR=/app/frontend/dist

RUN groupadd --gid 1000 bilder \
    && useradd --uid 1000 --gid 1000 --create-home --shell /usr/sbin/nologin bilder

WORKDIR /app

COPY pyproject.toml ./
COPY src/ ./src/
RUN pip install --no-cache-dir .

COPY --from=frontend-builder /build/frontend/dist ./frontend/dist

RUN mkdir -p /data/db /data/photos \
    && chown -R bilder:bilder /app /data

USER bilder

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)"

CMD ["uvicorn", "bilder.api.app:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips=*"]
