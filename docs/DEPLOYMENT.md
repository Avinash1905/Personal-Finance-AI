# Deployment Guide

## Local Development (Docker Compose)

```bash
docker compose -f infra/docker-compose.yml up --build
```

- API listens on `http://localhost:8000` (health probe at `/health`).
- Frontend dev server listens on `http://localhost:5173`.

## Environment Variables

| Variable | Default | Description |
| --- | --- | --- |
| `FINAI_ENV` | `development` | Runtime environment (`production` disables `/docs`) |
| `FINAI_CORS_ORIGINS` | `http://localhost:5173,...` | Comma-separated allowed CORS origins |
| `FINAI_RATE_LIMIT_CAPACITY` | `120` | Token-bucket burst size per client |
| `FINAI_RATE_LIMIT_REFILL` | `2.0` | Tokens refilled per second |
| `FINAI_API_PREFIX` | `/api/v1` | URL prefix for domain routers |

## Kubernetes & Helm

1. Build and push the multi-stage non-root image from `infra/Dockerfile`.
2. Deploy raw manifests via `kubectl apply -f infra/k8s/deployment.yaml`, or override defaults using `infra/helm/values.yaml`.
3. Verify `/ready` and `/health` probes pass and confirm HPA scaling targets (min 2, max 6 replicas at 70% CPU).
