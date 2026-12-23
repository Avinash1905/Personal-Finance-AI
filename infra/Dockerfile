# Multi-stage production Dockerfile for Personal Finance AI API
FROM python:3.11-slim AS builder

WORKDIR /build
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md ./
COPY src/ ./src/
RUN pip install --prefix=/install ".[api]"

FROM python:3.11-slim AS runtime

RUN groupadd --system finai && useradd --system --gid finai finai
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FINAI_ENV=production \
    PORT=8000

COPY --from=builder /install /usr/local
COPY --chown=finai:finai src/ ./src/

USER finai
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"

CMD ["uvicorn", "finai.api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
