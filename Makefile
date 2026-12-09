.PHONY: install lint type test smoke audit test-all api ingest eval eval-compare reindex up down logs e2e portfolio-charts

PYTEST_FAST = -m "not e2e and not llm"

install:
	uv sync
	uv run pre-commit install --hook-type pre-commit --hook-type commit-msg --hook-type pre-push

lint:
	uv run ruff check .
	uv run ruff format --check .

type:
	uv run mypy

test:
	uv run pytest $(PYTEST_FAST)

audit:
	uv run python scripts/audit.py

smoke:
	uv run python scripts/retrieval_smoke.py

test-all:
	uv run pytest

api:
	uv run uvicorn filinglens.api.main:build_app --factory --host 127.0.0.1 --port 8000

ui:
	uv run streamlit run src/filinglens/ui/streamlit_app.py

# Retrieval metrics of the three search modes on the dev split (no LLM, no network).
eval:
	uv run filinglens eval-retrieval

# Compare the newest answers run of this commit with the newest one of BASE (default main).
BASE ?= main
eval-compare:
	uv run filinglens eval-compare --base $(BASE)

ingest:
	uv run filinglens ingest data/raw

reindex:
	uv run filinglens reindex

# The API on http://127.0.0.1:8000 and the UI on http://127.0.0.1:8501, in containers.
up:
	docker compose up --build -d

down:
	docker compose down

logs:
	docker compose logs -f

# Paid (a few cents): the container setup with the real model, see scripts/e2e_compose_smoke.py.
e2e:
	docker compose build
	uv run python scripts/e2e_compose_smoke.py

# SVG charts of the recorded results into docs/portfolio/assets/charts (local, git-ignored).
portfolio-charts:
	uv run python scripts/make_portfolio_charts.py
