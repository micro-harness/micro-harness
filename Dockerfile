# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.

# Minimal Python-only runtime (zero runtime deps)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN groupadd -r harness && useradd -r -g harness -d /app -s /sbin/nologin harness

COPY pyproject.toml LICENSE README.md SOUL.md personality.yaml ./
COPY src ./src

RUN pip install --no-deps . \
    && mkdir -p /data/workspace \
    && chown -R harness:harness /app /data

USER harness

EXPOSE 8765

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/health', timeout=3)"

VOLUME ["/data"]

CMD ["python", "-m", "harness.server", "--host", "0.0.0.0", "--port", "8765", "--storage", "/data/state", "--workspace", "/data/workspace", "--coding-tools"]
