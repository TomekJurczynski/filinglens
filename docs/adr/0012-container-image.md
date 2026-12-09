# ADR 0012: container image and compose setup

Status: accepted (2026-12-09)

## Context

Increment 5.4 asks for `make up` to start the whole system on a clean computer. The defaults of the
tools do not fit: the lock file resolved `torch` for Linux with about 20 CUDA packages (several GB)
although the models run on the CPU, and the spec puts Langfuse and its Postgres in the compose file
although traces are local JSONL by default (ADR 0009).

## Decision

- One image for the API and the UI, two compose services with different commands. Multi-stage on
  `python:3.12-slim`, base images pinned by digest, user without root rights, healthchecks.
- `torch` becomes a direct dependency so that `uv` can take it from the PyTorch CPU index on Linux
  (`tool.uv.sources`). Image and CI use the same locked build; Windows keeps the PyPI wheel.
- The embedding model and the reranker are downloaded while the image is built, at the revisions of
  `config.py`, and the container runs with `HF_HUB_OFFLINE=1`.
- The build context is an allow list (`.dockerignore` starts with `**`): `.env`, `data/` and
  `docs/` cannot reach the image. Keys are given at run time; the UI service gets no model keys.
- Data is a bind mount (`FILINGLENS_DATA_DIR`, default `./data`). Ports are published on
  `127.0.0.1` only, because `API_KEY` is empty by default.
- No Langfuse in compose (the optional exporter still works against a hosted instance), and no image
  push to a registry.

## Consequences

- Changing `EMBED_MODEL` or `RERANK_MODEL` in a container needs a rebuild with new defaults, or
  `HF_HUB_OFFLINE=0`.
- The audit strips the `+cpu` label before asking for advisories, otherwise `torch` would be skipped.
- The build now depends on `download.pytorch.org`, Docker Hub, GitHub's registry and Hugging Face.
- On a Linux host the data folder must be writable by user 10001.
- A server deployment needs `API_KEY`, TLS and a reverse proxy; this setup is for one machine.
