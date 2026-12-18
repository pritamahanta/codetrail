# syntax=docker/dockerfile:1
FROM node:24-bookworm-slim AS assets
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./frontend/
RUN npm ci --prefix frontend --include=dev --ignore-scripts
COPY frontend/index.html frontend/vite.config.js ./frontend/
COPY frontend/src ./frontend/src
COPY frontend/public ./frontend/public
RUN npm run build --prefix frontend
COPY backend/analyzer/package.json backend/analyzer/package-lock.json ./analyzer/
RUN npm ci --prefix analyzer --omit=dev --ignore-scripts
COPY backend/analyzer/index.mjs ./analyzer/

FROM python:3.12-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PORT=8000 CODETRAIL_ENVIRONMENT=production \
    CODETRAIL_FRONTEND_DIR=/opt/codetrail/frontend
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates libstdc++6 libatomic1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 codetrail
COPY --from=assets /usr/local/bin/node /usr/local/bin/node
WORKDIR /opt/codetrail/backend
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/app ./app
COPY backend/migrations ./migrations
COPY backend/analyze.py backend/alembic.ini ./
COPY --from=assets /build/analyzer ./analyzer
COPY --from=assets /build/frontend/dist /opt/codetrail/frontend
RUN mkdir -p /opt/codetrail/.data && chown codetrail:codetrail /opt/codetrail/.data
USER codetrail
EXPOSE 8000
CMD ["sh", "-c", "exec python -m uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
