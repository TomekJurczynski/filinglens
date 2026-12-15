# Changelog

All notable changes are listed here, following [Keep a Changelog](https://keepachangelog.com/).

## [Unreleased]

## [1.1.0] - 2026-12-15

### Changed

- Defaults `RERANK_BLEND=0.3` (was 0) and `TOP_K_FINAL=8` (was 6). Rung 1 (v1.0.0) is `RERANK_BLEND=0` with `TOP_K_FINAL=6`; set both to get it back. The index and the other settings are unchanged.
- Decided on a held-out set of 72 questions written outside the coding session, run once under a rule fixed beforehand (docs/eval-history.md). The rule was met, but the gain is small and within uncertainty: 5 wins and 1 loss against rung 1 (66 ties), correctness 0.77 to 0.81, 95% interval of the paired difference [0.000, 0.076]. Faithfulness 94% to 95%.
- Cost: the generator costs 1.14x per question (8 chunks instead of 6); the judge and the index are unchanged.
- Known weakness, not fixed: about 15% of answerable questions are wrongly refused (10 and 9 of 61).

### Added

- `scripts/heldout_summary.py`: writes `evals/summaries/heldout_v2_summary.json`, the aggregates of the held-out comparison; the README table is generated from it. The result files themselves stay local.
- Stage 7 analysis tools: an evidence funnel, free hypothesis tests (query instruction, larger embedder, larger reranker; all rejected) and `scripts/answer_gate.py`, which applies the acceptance rule exactly.

## [1.0.0] - 2026-12-09

First stable release: the API of 0.5.0 is now stable. Quality is stated in the README ("Known
limitations"); the targets of the spec for retrieval and correctness are not met.

### Added

- Final reports carry 95% intervals (Wilson for shares, seeded bootstrap for means) and refusals as counts (ADR 0010).
- One run on the test split (docs/eval-history.md): Hit@5 0.82, MRR 0.59, correctness 0.70, faithfulness 0.96.

- `make e2e`: a paid smoke test of the containers with the real model, including three documents with instructions inside (results in docs/eval-history.md).
- CI builds the image, starts it without a network and scans it with Trivy (ADR 0013).
- Docker: `make up`, `make down`, `make logs` run the API and the UI from one image (non-root, healthchecks, models inside, ports on 127.0.0.1; ADR 0012). Linux installs take `torch` without CUDA.
- Hostile document tests (a poisoned PDF, hostile file names) and a dependency audit in CI (`make audit`, ADR 0011).
- `filinglens reindex` (`make reindex`, `make ingest`): builds a new collection beside the working one, runs a quick Hit@5 check on 10 dev questions, switches the manifest atomically and only then drops the old collection; refuses to lose documents that have no source file.
- `/ready` also reports models that failed to load at startup (they are now loaded when the server starts), a missing `LLM_MODEL`, an unwritable data folder and companies without chunks.
- `API_KEY` is enforced: with it set, every path except `/health` and `/ready` needs `X-API-Key` (401 `unauthorized`). Until now the setting was required in `prod` but never checked.
- `RATE_LIMIT` is enforced on POST endpoints (429 `rate_limited` with `Retry-After`), a sliding window per client address in memory (one server process).
- `eval-answers --k N`: the evidence budget per retrieval group (default `TOP_K_FINAL`, 6). Budget 10 failed its pre-registered gate 1 on faithfulness (docs/eval-history.md); the default is unchanged.

### Changed

- `/compare` (prompt `compare_v2`): a company with no findings is spoken about by code only. The summary may not mention it (checked by name and ticker, otherwise replaced by a plain sentence) and the code appends "No findings for <company> in the retrieved excerpts." The prompt omits the evidence block of a company that did not pass the relevance gate.

### Fixed

- A setting written as `KEY=   # comment` is unset also when Docker reads the file (compose took the comment as the value, which switched `API_KEY` on with the text of `.env.example`).
- Document text can no longer open or close a `<facts>` or `<company>` block of a prompt (only `<document>` was neutralised).
- A company known only from an uploaded PDF was `404` on `/ask`, `/report` and `/compare`: the ticker was guessed from the file name.

## [0.5.0] - 2026-12-07

### Added

- `POST /compare` (docs/03): two companies on one aspect, per-company retrieval with the relevance gate, one synthesis call (`compare_v1`), the same citation guard per company, periods filled by code; a "Compare" tab in the UI.
- Retrieval smoke in CI (`scripts/retrieval_smoke.py`, `make smoke`): Hit@5 of the hybrid retriever on a fixed synthetic set of 24 questions, no LLM and no network; the check fails when Hit@5 is more than 0.03 below `tests/fixtures/smoke/baseline.json`. It guards the retrieval code, not model quality (that is `make eval`).
- The Langfuse exporter is tested only against a mock, not a real Langfuse instance.

## [0.4.0] - 2026-12-07

### Added

- Request tracing (ADR 0009): `/ask` and `/report` write one JSON line per request to `<DATA_DIR>/traces/<date>.jsonl` with stages (retrieval, synthesis, guard; per area for a report), latency, tokens, cost, chunk ids and the guard outcome; responses carry `X-Cost-USD` and `X-Trace-Id`. No texts or secrets unless `TRACE_DEBUG`, and secrets are redacted even then. Optional Langfuse exporter over HTTPS (off by default, no SDK, no Docker).
- Judge hardening: a disk cache of judge answers (a re-run of unchanged answers costs nothing), a separate judge budget (`--judge-budget`, default 1.5 USD), and an immediate stop with a resume hint on credit or key errors; `--judge-model` for `judge-rejudge` and `rejudge-run`.
- Question-derived retrieval scoping (`--scoping company|document`), the qa_v4 prompt and report_v2, derived XBRL values (total debt, year-over-year changes) and citations of the facts block (ADR 0007).
- The agent (LangGraph, verified verdicts per unit, stop condition in code) and the two-step agent, kept as documented experiments (ADR 0008: per-company retrieval is the product).
- Experimental ingestion flags `--table-headers` and `--context-prefix` (off by default, results in docs/eval-history.md), `scripts/relevance_distribution.py`, `scripts/failure_analysis.py`.

### Changed

- Judge v3: claim-level faithfulness against the full text of the retrieved chunks, a binary "faithful" label, and results that keep the evidence they were judged on.
- The relevance threshold margin is documented (docs/eval-history.md, `config.py`); the value 0.63 is unchanged.

## [0.3.0] - 2026-12-07

### Added

- Answer evaluation (`filinglens eval-answers`): the real pipeline on the dataset, scored by an LLM judge of another family (faithfulness, correctness) and by code (refusal outcome, citation validity, dropped citations); every (company, fiscal year) of a question is searched on its own. Each finished question goes to a journal, and `--resume-from` continues a run after a crash or a rate limit.
- Refusals are broken down by cause (`relevance`, `model`, `guard:<rule>`), and premise corrections flagged as refusals are listed.
- `filinglens eval-compare` / `make eval-compare BASE=main`: metric differences between two runs and the questions that got worse; an Evaluation tab in the UI.
- Judge calibration: `judge-sample`, `judge-rate` and `judge-agreement` for the 30 hand ratings (target agreement 85%).
- SEC EDGAR client (ticker to CIK, filings, company facts) with a rate limiter, retries and a disk cache; XBRL facts in SQLite (period found by dates, tag candidates, derived percentage change by code); facts reach the prompt (`qa_v2`) and the citation guard.
- Baseline risk and opportunity report (`POST /report`, Report tab): eight fixed areas, one guarded call per area.
- Cost cap from response tokens and a price table in `config.py` (`BudgetExceededError`); a judge client without temperature and without fallback; retries that honour the provider's "try again in" hint.
- `docs/eval-history.md`: baseline results, why answerable questions are refused, a proposal to relax the number rule (not applied), retrieval results and the chunk-size decision.

### Changed

- `MIN_RELEVANCE_SCORE` is 0.63 (calibrated on the best vector cosine; see the comment in `config.py`).

### Added

- Retrieval metrics (Hit@k, MRR, Recall@k, Precision@k; per document group for comparison and year-over-year questions; aggregates overall, per category and per author), `filinglens eval-retrieval` / `make eval` and versioned results in `evals/results/`. First results for the three search modes and chunk sizes 600, 900 and 1200 on the dev split.
- `qa_v1.jsonl`: 100 questions (draft plus 70 external), frozen, with a seeded test split of 20 records; `gold_chunk_ids` now include every chunk of the document that contains the quote, in any section; `check-dataset` also checks the declared section. Supporting quotes added to nine draft records, q008 answer in the filing's own units.
- Evaluation dataset schema and loader (`QARecord`, `filinglens check-dataset`), gold chunk resolution from quotes, and the `filinglens label` helper that finds candidate chunks and records verbatim quotes as gold evidence.
- `scripts/calibrate_relevance.py` compares the vector cosine and the reranker score as relevance signals.
- `GET /chunks/{chunk_id}` returns the full chunk behind a citation; the UI loads it on demand. The 413 error code is `file_too_large`, as in docs/03.

## [0.2.0] - 2026-12-06

### Added

- BM25 index per company, cached by company and index version.
- Reciprocal Rank Fusion and the `hybrid` retrieval mode (vector + BM25); retrievers now return the best vector cosine separately from the fused chunks, and the relevance threshold uses it.
- Cross-encoder reranker (pinned revision, lazy load) and the `hybrid_rerank` retrieval mode: RRF top 15 reordered by the cross-encoder, top 6 kept.
- Citation guard: chunk ids must be evidence, quotes verified (exact or fuzzy with identical numbers), numbers in answers matched exactly against cited chunks; `/ask` reports `dropped_citations`; answers that fail the guard become `insufficient_evidence`.
- `POST /ingest` (HTML filings and PDFs, type/size/name checks, background job) and `GET /ingest/{job_id}`; the manifest is written atomically.
- Streamlit UI (`make ui`): companies table, upload with job status, questions with expandable citations, periods line, cost and time, disclaimer footer.

## [0.1.0] - 2026-12-06

### Added

- Project skeleton: uv, ruff, mypy, pytest, pre-commit hooks and Makefile.
- CI workflow, Dependabot, PR template and ADRs 0001-0003.
- Settings with validation, `.env.example` and structured JSON logging.
- Pydantic schemas (findings, reports, answers, chunks, API) and `VectorStore`, `Retriever`, `LLMClient` protocols.
- HTML parser for 10-K filings: Item sections, pipe-separated tables, fiscal year and period end from dei fields.
- PDF parser: text and pipe-separated tables per page, with a page limit.
- Chunker with a guaranteed 120 character overlap, stable chunk ids and paragraph-accurate citation labels.
- Chroma vector store, embedding in batches, index manifest and the `filinglens ingest` command.
- LiteLLM client with retries, fallback model, cost tracking and validated JSON output with one correction retry.
- Vector Q&A with the qa_v1 prompt and a relevance threshold; FastAPI app with /health, /ready, /companies and /ask, unified error format and request ids.
