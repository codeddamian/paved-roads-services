# syntax=docker/dockerfile:1
# Paved Road golden-path Dockerfile for a Python (uv) service.
# Stage 1 installs exact, hash-checked dependencies; stage 2 is a tiny runtime with no shell, no pip, non-root.

# ---- build stage: has tools, thrown away at the end ----
FROM python:3.13-slim-trixie@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534 AS build
COPY --from=ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f /uv /bin/uv
WORKDIR /src
# Dependencies first: this layer is cached until uv.lock changes, so code edits rebuild in seconds.
COPY pyproject.toml uv.lock ./
RUN uv export --frozen --no-dev --format requirements-txt -o requirements.txt \
 && uv pip install --no-cache --target /deps -r requirements.txt

# ---- runtime stage: only Python + our code ----
# Distroless: no shell, no package manager, runs as user 65532 ("nonroot").
FROM gcr.io/distroless/python3-debian13:nonroot@sha256:ea9e345788506e3b546f48ac256f461ab4c98bd08360878ae27fb1ec500304f0
WORKDIR /app
COPY --from=build /deps /deps
COPY app ./app
ENV PYTHONPATH=/deps \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
USER 65532:65532
EXPOSE 8001
ENTRYPOINT ["python3", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001"]
