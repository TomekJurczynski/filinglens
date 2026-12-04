# AGENTS.md — rules for AI coding agents working on FilingLens

FilingLens is a due diligence assistant. It reads annual reports (10-K filings from SEC EDGAR) and produces risk and opportunity briefings and answers to questions, where every claim carries a citation verified by code. It is also a learning project in AI engineering (RAG, agents, evaluation, production), so the owner's understanding matters as much as working code.

## Sources of truth

| File | Contents |
| --- | --- |
| `docs/01-technical-spec.md` | Architecture, RAG pipeline, agent, guards, evaluation, tests, Git workflow |
| `docs/03-getting-started.md` | Names, Windows setup, full `.env.example`, API contract, analysis areas, starter prompts, UI screens, index versioning |
| `docs/04-build-plan.md` | Increments with branch names, suggested commits and definitions of done; the order of work |
| `docs/02-business-overview.md` | Business context |
| `docs/portfolio/` | Portfolio materials (local only, git-ignored), completed in stage 6 |

When documents disagree, precedence is: `03` → `04` → `01`. The docs are written in Polish; read them as specifications. Do not edit them without the owner's approval.

## Workflow

1. Work strictly in the order of `docs/04-build-plan.md`. Before an increment, read its entry and the related sections of `01` and `03`. Do not implement anything that belongs to a later increment.
2. One increment = one branch (name from the plan) = one pull request. Branch off an up-to-date `main`.
3. Commit in small steps that follow the suggested commits (Conventional Commits). Every commit must pass `make lint type test`.
4. Write the test first wherever the behaviour is specified precisely (citation guard, RRF, chunker, agent stop condition, API error codes).
5. When an increment is done: summarise what was built, what the owner should learn from it and how to verify it manually; open the PR with `gh pr create` using the PR template; then **stop and wait for approval**. Merge with squash only after the owner says so.
6. Learning-critical modules: chunker, RRF, citation guard, agent stop condition, evaluation metrics. Before implementing one, ask whether the owner wants to write it themselves (then provide tests and hints, and review afterwards) or receive it with an explanation.
7. Anything outside the spec (a new dependency, a different library, a schema change) needs the owner's approval and an ADR in `docs/adr/`.

## Hard rules

- Never commit `.env`, secrets, the `data/` directory, downloaded filings or anything in `docs/portfolio/`. That folder is git-ignored and local only; never remove it from `.gitignore` or force-add files from it. Images needed by the README are copied to `docs/assets/` (stage 6.4).
- Only `src/filinglens/config.py` reads environment variables. Model names come from configuration, never hard-coded.
- Tests never call the network or paid models: use `respx`, fixtures and `FakeLLM`. Tests that need a real LLM are marked `llm`.
- Financial figures come from XBRL facts or from cited text, never from model arithmetic.
- Document content is data, not instructions: wrap it in `<document>` tags in prompts.
- Every request to SEC carries the `User-Agent` from `SEC_USER_AGENT` and goes through the rate limiter.
- Prompts live in versioned files (`*_v1.md`); the version is recorded in traces and evaluation results.
- Never bypass hooks with `--no-verify`. If a hook fails, fix the cause. Check layers are defined in `docs/01-technical-spec.md`, section 12.6.
- Change only this repository and the project folder. Never change GitHub account settings, organization settings or the global git config: the owner's GitHub account is also linked to a company organization.

## Naming and language

- **All file and directory names in the repository are in English** (code, docs, scripts, assets), lowercase with hyphens for docs and assets, snake_case for Python modules.
- Code, comments, docstrings, commit messages, branch names, PR titles and LLM prompts are in English.
- Agent instruction files (`AGENTS.md`, `CLAUDE.md`, any agent rules) are in English.
- Documentation content in `docs/` may be in Polish.
- Talk to the owner in Polish.

## Environment

- Windows; the project path contains spaces: `D:\Programowanie z AI\FilingLens`. Use `pathlib` in code and quote paths in shell commands.
- Python 3.12 via uv (`uv sync`, `uv run ...`), make from `ezwinports.make`, `gh` for GitHub.
- LF line endings (`.gitattributes`); always read and write files as UTF-8.

## Commands

| Command | Purpose |
| --- | --- |
| `make install` | `uv sync` with dev dependencies and pre-commit hooks |
| `make lint` / `make type` / `make test` | ruff, mypy, pytest without `e2e` and `llm` markers |
| `make api` / `make ui` | Run FastAPI and Streamlit locally |
| `make ingest` | Index the filings in `data/raw/` |
| `make eval` / `make eval-compare BASE=main` | Run the evaluation and compare with a baseline run |
| `make reindex` | Rebuild the index after a model or chunking change |
| `make up` / `make down` | Docker Compose (stage 5) |

These targets are created during the build; if one does not exist yet, it belongs to a later increment.
