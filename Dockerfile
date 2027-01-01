# syntax=docker/dockerfile:1

FROM python:3.12-slim

ARG SNAGLINE_EXTRAS=""

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HOME=/home/snagline

WORKDIR /app

RUN groupadd --system --gid 10001 snagline \
    && useradd --system --uid 10001 --gid snagline \
       --home-dir /home/snagline --create-home --shell /usr/sbin/nologin snagline

COPY pyproject.toml README.md LICENSE NOTICE ./
COPY src ./src

RUN if [ -n "${SNAGLINE_EXTRAS}" ]; then \
        python -m pip install --no-cache-dir ".[${SNAGLINE_EXTRAS}]"; \
    else \
        python -m pip install --no-cache-dir .; \
    fi

USER snagline

EXPOSE 8787

HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD ["python", "-c", "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8787/health', timeout=2).status == 200 else 1)"]

CMD ["snagline", "serve", "--host", "0.0.0.0", "--port", "8787"]
