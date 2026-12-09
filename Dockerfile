# syntax=docker/dockerfile:1
# One image for the API and the UI (docker-compose.yml). Decisions: docs/adr/0012.
# Base images are pinned by digest; update the tag and the digest together.
ARG PYTHON_IMAGE=python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

FROM ghcr.io/astral-sh/uv:0.13.10@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f AS uv

FROM ${PYTHON_IMAGE} AS builder
COPY --from=uv /uv /usr/local/bin/uv
# Two installers at a time: bytecode compilation on all cores has exhausted the memory of a
# Docker Desktop VM and taken the engine down.
ENV UV_COMPILE_BYTECODE=1 \
    UV_CONCURRENT_INSTALLS=2 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app

# Dependencies first: this layer changes only with the lock file.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,id=filinglens-uv,target=/root/.cache/uv \
    uv sync --locked --no-default-groups --group ui --no-install-project

# The models at the pinned revisions of config.py: this layer changes only with config.py.
COPY src/filinglens/__init__.py src/filinglens/config.py /stub/filinglens/
COPY scripts/download_models.py /stub/
RUN HF_HOME=/opt/hf HF_HUB_DISABLE_TELEMETRY=1 PYTHONPATH=/stub \
    /app/.venv/bin/python /stub/download_models.py

# The project itself, installed (not editable), so the runtime stage needs no source tree.
COPY README.md LICENSE ./
COPY src ./src
RUN --mount=type=cache,id=filinglens-uv,target=/root/.cache/uv \
    uv sync --locked --no-default-groups --group ui --no-editable

FROM ${PYTHON_IMAGE} AS runtime
# Debian security fixes released after the pinned base image (the CI image scan asks for them).
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --create-home app
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
COPY --from=builder /opt/hf /opt/hf
# `filinglens reindex` checks the new index with a few dev questions.
COPY evals/datasets/qa_v1.jsonl evals/datasets/
RUN mkdir data && chown app:app data
ENV PATH=/app/.venv/bin:$PATH \
    HF_HOME=/opt/hf \
    HF_HUB_OFFLINE=1 \
    HF_HUB_DISABLE_TELEMETRY=1 \
    ANONYMIZED_TELEMETRY=False \
    LITELLM_LOCAL_MODEL_COST_MAP=True \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1
USER app
EXPOSE 8000 8501
HEALTHCHECK --interval=15s --timeout=5s --start-period=90s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"]
CMD ["uvicorn", "filinglens.api.main:build_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
