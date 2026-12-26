# Docker Compose deployment

The repository includes a production-oriented `Dockerfile` and
`docker-compose.yml` that run the FastAPI service as a non-root user with
persistent storage and a built-in healthcheck.

## Offline mode (default)

```bash
docker compose up --build
```

Verify the container is healthy and serving requests:

```bash
curl -s localhost:8000/health
curl -s -X POST localhost:8000/chat \
  -H 'content-type: application/json' \
  -d '{"message": "Where is my order ORD-1002?"}'
```

## Live Claude mode

Pass `SUPPORT_LIVE=1` and your `ANTHROPIC_API_KEY` at launch time:

```bash
SUPPORT_LIVE=1 ANTHROPIC_API_KEY=sk-ant-... docker compose up --build
```

`docker-compose.yml` forwards both variables into the `api` service without
baking secrets into the image.

## Container details

| Property | Value |
| --- | --- |
| Base image | `python:3.11-slim` |
| Runtime user | `appuser` (non-root) |
| Exposed port | `8000` (`uvicorn support_system.api.app:app --host 0.0.0.0 --port 8000`) |
| Persistent volume | `support-data:/app/data` (holds `support.db` and `traces.jsonl`) |
| Healthcheck | `GET http://localhost:8000/health` every 30s (`timeout=5s`, `start-period=10s`, `retries=3`) |
| Restart policy | `unless-stopped` |
