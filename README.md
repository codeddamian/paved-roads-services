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

## CI: tested, scanned, signed images ([`.github/workflows/ci.yml`](.github/workflows/ci.yml))
**Problem:** an image is code that will run in the cluster. Without checks, nobody can say what's in it, whether it has known holes, or who built it.
**Decision:** GitHub Actions builds every change the same way, blocks risky images, and signs what it ships, with no stored passwords or keys.

| Stage | Runs on | What it proves |
|---|---|---|
| `test` (pytest, both services in parallel) | every PR + `main` | the code works |
| build with the golden-path Dockerfile | every PR + `main` | the image builds the same way every time |
| **Trivy gate** (fixable HIGH/CRITICAL → fail) | every PR + `main` | no known, fixable serious holes ship |
| push to GHCR (`ghcr.io/codeddamian/orders`, `…/payments`) | `main` only | images come only from reviewed code |
| SBOM (syft, SPDX) | `main` only | we know every package inside |
| **cosign keyless** sign + SBOM attestation, by digest | `main` only | anyone can check it was built by this workflow on `main` |

Safety built in: every action pinned to a full commit SHA, least-privilege permissions (only the image job may push or sign),
`GITHUB_TOKEN` + OIDC instead of stored secrets, scan **before** push, sign the **digest** (tags can move). `main` is protected: PR + all 4 checks green.

### Proof: the pipeline is green
The `main` run after merging PR #2: tests, then both images, in 2m 13s.
![CI run on main: test and image jobs green](docs/images/ci-run.png)

Every step of `image (orders)`: build, Trivy gate, push, SBOM, sign. The actions show as pinned SHAs.
![Steps of the image job](docs/images/ci-image-steps.png)

The run summary gives the exact image digest and the command to verify it.
![Run summary with image digest and verify command](docs/images/ci-summary.png)

### Proof: the signature is real, and only our workflow passes
With no login, `cosign verify` checks the image against this repo's workflow on `main`. The signature, the public transparency log (Rekor) and the certificate all check out.
![cosign verify passes](docs/images/cosign-verify.png)

The same image checked against a different identity (`someone-else/repo`) is **rejected**. The certificate says who really built it.
In Phase 6, Kyverno runs this check in the cluster and refuses unsigned images.
![cosign verify with the wrong identity fails](docs/images/cosign-wrong-identity.png)

### How it reaches the cluster
CI stops at "signed image in GHCR"; it never gets cluster credentials. The [paved-roads](https://github.com/codeddamian/paved-roads) GitOps repo
pins each image by digest, and Argo CD deploys it. Today the digest is updated by a PR; next it will be opened automatically.
