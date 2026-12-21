# paved-roads-services

Two tiny demo services for the [Paved Road](https://github.com/codeddamian/paved-roads) platform.
They exist to show the platform: build, scan, sign, deploy, observe. The app logic is deliberately small.

| Service | Port (local) | What it does |
|---|---|---|
| `payments` | 8001 | `POST /payments`: approves amounts up to 1000, declines above |
| `orders` | 8000 | `POST /orders`: asks `payments` to charge, stores the order; `GET /orders/{id}` |

Both have `/healthz` (liveness) and `/readyz` (readiness) for Kubernetes probes, and a `/docs` page.

## Run locally (needs [uv](https://docs.astral.sh/uv/))
```bash
cd payments && uv run --python 3.13 uvicorn app.main:app --port 8001     # terminal 1
cd orders && uv run --python 3.13 uvicorn app.main:app --port 8000       # terminal 2
curl -s -X POST localhost:8000/orders -H 'content-type: application/json' -d '{"item":"book","amount":20}'
```

## Test
```bash
(cd payments && uv run --python 3.13 pytest -q)
(cd orders && uv run --python 3.13 pytest -q)
```
