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

## Container images (golden-path Dockerfile)
Each service has a two-stage `Dockerfile`:
1. **Build stage** (`python:3.13-slim`): `uv` installs the exact, hash-checked versions from `uv.lock`.
2. **Runtime stage** (`gcr.io/distroless/python3-debian13:nonroot`): only Python, the dependencies and our code.
   No shell, no package manager, runs as user `65532`. Base images are pinned by digest.

Measured on `orders` (2026-12-21, Trivy), against the "first try" in [docs/Dockerfile.naive](docs/Dockerfile.naive):

| | Naive (`python:3.13`, root) | Golden path (distroless, non-root) |
|---|---|---|
| Size | 1.66 GB | **108 MB** (15× smaller) |
| Known CVEs | 3,031 (4 critical, 359 high) | **270** (0 critical) |
| Fixable HIGH/CRITICAL (the CI gate) | 5, **gate fails** | **0, gate passes** |
| CVEs in our Python libraries | | **0** |
| User | root | 65532 (non-root) |
| Shell inside | yes | **none** (`sh`: not found) |

The 270 that remain are all in Debian base packages with no fix released yet; the gate (`--ignore-unfixed`) blocks only what we can actually fix.
It also runs with `--read-only --cap-drop ALL --security-opt no-new-privileges`, which is how Kubernetes will run it.

```bash
docker build -t orders:dev orders && docker build -t payments:dev payments
docker network create shop
docker run -d --rm --name payments --network shop payments:dev
docker run -d --rm --name orders --network shop -e PAYMENTS_URL=http://payments:8001 -p 8000:8000 orders:dev
curl -s -X POST localhost:8000/orders -H 'content-type: application/json' -d '{"item":"book","amount":20}'
```
