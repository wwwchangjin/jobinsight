FROM node:22-alpine AS frontend

WORKDIR /build/frontend
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.11-slim AS runtime

ARG PIP_INDEX_URL=https://pypi.org/simple

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    JOBINSIGHT_PROJECT_ROOT=/app \
    JOBINSIGHT_DEMO_MODE=1 \
    JOBINSIGHT_HOST=0.0.0.0 \
    JOBINSIGHT_PUBLIC_DB=/data/public-showcase.db \
    PORT=8787

WORKDIR /app

RUN groupadd --system jobinsight \
    && useradd --system --gid jobinsight --home-dir /app jobinsight \
    && mkdir -p /data \
    && chown jobinsight:jobinsight /data

COPY pyproject.toml README.md ./
COPY backend ./backend
RUN pip install --no-cache-dir --index-url "${PIP_INDEX_URL}" .

COPY config ./config
COPY data/synthetic ./data/synthetic
COPY scripts/run_local.py scripts/serve_public.py scripts/classroom_access.py ./scripts/
COPY --from=frontend /build/frontend/dist ./frontend/dist

RUN chown -R jobinsight:jobinsight /app

USER jobinsight

VOLUME ["/data"]
EXPOSE 8787

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.getenv('PORT', '8787') + '/api/health', timeout=4)"]

CMD ["python", "scripts/serve_public.py"]
