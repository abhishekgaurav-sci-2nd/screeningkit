# Backend image. Build from the project root with:  docker compose build backend
# (or: docker build -f backend/Dockerfile .). The image also installs the top-level ai/ package.
# Files left out of the build are listed in backend/Dockerfile.dockerignore.
ARG PIP_INDEX_URL=
FROM node:22-slim AS node
FROM python:3.12-slim
ARG PIP_INDEX_URL
ENV PIP_INDEX_URL=${PIP_INDEX_URL} PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
# Node 22 runs candidates' code in its permission mode (no files, processes or network). See app/core/runner.py.
COPY --from=node /usr/local/bin/node /usr/local/bin/node
RUN useradd --create-home --uid 10001 app && mkdir -p /srv/data && chown app:app /srv/data
WORKDIR /srv/backend
COPY backend/requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock
COPY backend/alembic.ini ./
COPY backend/migrations ./migrations
COPY backend/app ./app
# The AI features package. --no-deps: requirements.lock above already pins what it needs (boto3).
COPY ai /srv/ai
RUN pip install --no-cache-dir --no-deps /srv/ai
USER app
ENV APP_ENV=production DATA_DIR=/srv/data
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --retries=5 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/ready')"
# Only the web container talks to this one, over the private network, so forwarded headers can be trusted here.
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
