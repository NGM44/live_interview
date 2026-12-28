# Two images from one file: `web` is the site, `observer` listens to the calls.
# compose.yaml runs both, together with the LiveKit server.

# The stages below build side by side, and each step is only repeated when its own files change.

FROM node:24-bookworm-slim AS web-build
WORKDIR /app/web
ENV NEXT_TELEMETRY_DISABLED=1
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web ./
RUN npm run build && rm -rf .next/cache && npm prune --omit=dev

FROM node:24-bookworm-slim AS web
WORKDIR /app/web
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 NODE_OPTIONS=--disable-warning=ExperimentalWarning DATA_DIR=/data
# A new volume takes over this folder's owner, so the app can write to it without being root.
RUN mkdir /data && chown node:node /data
COPY --from=web-build --chown=node:node /app/web ./
USER node
VOLUME /data
EXPOSE 3000
CMD ["node_modules/.bin/next", "start", "-H", "0.0.0.0"]

FROM python:3.12-slim-bookworm AS models
WORKDIR /app/agent
# If this folder already has the models, they are used. Whatever is missing gets downloaded.
COPY agent/models* ./models/
COPY agent/download_models.py ./
RUN python download_models.py

FROM python:3.12-slim-bookworm AS observer-packages
COPY --from=ghcr.io/astral-sh/uv:0.10.9 /uv /bin/uv
WORKDIR /app/agent
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1
COPY agent/pyproject.toml agent/uv.lock ./
RUN uv sync --frozen --no-dev --no-cache

FROM python:3.12-slim-bookworm AS observer
# MediaPipe needs these to load, even though the observer has no screen or speakers.
RUN apt-get update \
  && apt-get install -y --no-install-recommends libegl1 libgl1 libgles2 libglib2.0-0 libportaudio2 \
  && rm -rf /var/lib/apt/lists/*
RUN useradd --create-home observer
WORKDIR /app/agent
ENV PYTHONUNBUFFERED=1
COPY --from=models /app/agent/models ./models
COPY --from=observer-packages /app/agent/.venv ./.venv
COPY agent/*.py agent/speech.config ./
USER observer
CMD [".venv/bin/python", "main.py", "start"]
