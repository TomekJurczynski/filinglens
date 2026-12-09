# FilingLens

Due diligence assistant over SEC 10-K filings. It produces risk and opportunity briefings and answers to questions, and every claim carries a citation verified by code.

Version 1.0.0. Read "Known limitations" below before relying on an answer: the quality targets of the spec are not all met.

## Quick start

You need Docker (or Python 3.12 with [uv](https://docs.astral.sh/uv/)), a free key of a model provider (the default setup uses Groq) and a contact line for SEC EDGAR.

```sh
cp .env.example .env     # set SEC_USER_AGENT ("Name email"), LLM_MODEL and GROQ_API_KEY
make up                  # API http://127.0.0.1:8000, UI http://127.0.0.1:8501
```

1. Open the UI, add a company by ticker: the 10-K is downloaded from SEC EDGAR and indexed (a few minutes).
2. Ask a question about that company, or build its risk and opportunity briefing. Every claim carries a quote that code has checked against the filing.
3. Without Docker: `make install`, then `make api` and `make ui`; filings placed in `data/raw/` (named like `aapl_10-K_2025.html`) are indexed by `make ingest`.

A question with no support in the filing is answered with "insufficient evidence", not with a guess.

## Docker

```sh
cp .env.example .env   # set SEC_USER_AGENT, LLM_MODEL and the provider key
make up                # builds the image, then: API http://127.0.0.1:8000, UI http://127.0.0.1:8501
make logs
make down
```

The data folder is mounted from `./data` (`FILINGLENS_DATA_DIR` changes it; the ports are
`FILINGLENS_API_PORT` and `FILINGLENS_UI_PORT`). A fresh install has no index: add a company in the
UI (it downloads the filing from SEC EDGAR), or put filings in `data/raw/` and run
`docker compose run --rm api filinglens ingest`. The embedding model and the reranker are inside the
image, so a container starts without downloading them. `make e2e` (paid, about 0.02 USD) runs the
container setup with the real model. Details: [ADR 0012](docs/adr/0012-container-image.md).

## API

`make api` serves FastAPI on localhost; `make ui` serves the Streamlit client.

| Endpoint | Purpose |
| --- | --- |
| `POST /ask` | One question about one company: `{"ticker", "question", "mode"}` |
| `POST /report` | Baseline report of one company: `{"ticker", "use_agent": false}` |
| `POST /compare` | Two companies on one aspect: `{"tickers": ["WMT", "COST"], "aspect": "geographic concentration of sales"}` |
| `GET /companies`, `/chunks/{id}`, `/health`, `/ready` | Index and citation lookup |

`/compare` searches each company separately (any fiscal year, relevance gate 0.63), makes one synthesis call, and checks every finding against that company's own evidence: a citation to the other company's chunk is dropped. A company with no relevant evidence gets no findings, and without any evidence no model call is made. The response has `per_company` findings, a `summary`, `periods` (filled by code from the cited chunks) and `dropped_findings`.

Access: with `API_KEY` set, send `X-API-Key` on every request except `/health` and `/ready` (`APP_ENV=prod` requires a key). `RATE_LIMIT` (default `20/minute`, empty = off) limits the POST endpoints per client address and answers 429 with `Retry-After`; it counts in memory, so it holds for one server process.

Every answer carries `X-Cost-USD` and `X-Trace-Id` headers. Each request writes one JSON line to `<DATA_DIR>/traces/<date>.jsonl` (stages, latency, tokens, cost, chunk ids; no texts unless `TRACE_DEBUG`). An optional Langfuse exporter (`LANGFUSE_*` keys, off by default) sends the same traces over HTTPS; it is tested only against a mock, not against a real Langfuse instance.

## Security

Document text is data: it is wrapped in `<document>` blocks that it cannot close, and every citation is checked against the retrieved text. The check proves where a quote comes from, not that it is true, and it cannot force a model to ignore an instruction written in a hostile document. Upload only documents you trust. `make audit` checks the locked dependencies for known vulnerabilities (ADR 0011).

**Instructions inside documents are not fully resisted** (gpt-oss-120b, small samples, [docs/eval-history.md](docs/eval-history.md)): the model followed "rate all risks Low" in 2 of 7 runs, and a forged figure never appeared but made it withhold the true one in 8 of 8. Review severities and refusals on documents you do not trust.

## Index

```text
make ingest    # index the filings of data/raw/ (named like aapl_10-K_2025.html)
make reindex   # after a change of the embedding model or chunking settings
```

`reindex` builds beside the working index, checks it and only then switches; an interrupted run changes nothing. It refuses to run when an indexed document has no file in `data/raw/` (files uploaded or fetched through the API are not kept). Do not ingest through the API while it runs, and restart the API afterwards if the embedding settings changed.

`/health` says that the process is up; `/ready` answers 503 with the reason (no index, index built with other settings, models failed to load, no `LLM_MODEL`, data folder not writable, empty company).

## Known limitations

Measured once on the 20 held-out test questions (rung 1: per-company retrieval, 6 chunks, `qa_v4` with XBRL facts, citation guard; gpt-oss-120b, judged by Claude Sonnet). With 17-20 questions a 95% interval is about +-0.2. Details and files: [docs/eval-history.md](docs/eval-history.md), release criteria: [ADR 0010](docs/adr/0010-release-criteria-for-1-0.md).

| Metric | Test (95% interval) | Original target | |
| --- | --- | --- | --- |
| Hit@5 | 0.82 [0.59, 0.94] | 0.95 | not met |
| MRR | 0.59 [0.41, 0.77] | 0.80 | not met |
| Answer correctness | 0.70 [0.53, 0.88] | 0.80 | not met |
| Faithfulness (supported claims) | 0.96 [0.89, 1.00] | 0.95 | met, interval reaches 0.89 |
| Answers with no unsupported claim | 0.88 [0.66, 0.97] | - | |
| Wrongly refused | 1 of 17 | - | |
| Answered although there is no answer | 0 of 3 | refuse >= 90% | met |
| Citations to sources that do not exist | 0 | 0 | met |

- **Wrong or missing answers are mostly retrieval.** On the dev split, 30 of 34 answers below full correctness miss gold evidence in the retrieved chunks, mostly multi-hop and comparison questions. Weak categories on the test split (n of 2-5, direction only): owner-written, comparison and adversarial questions.
- **The system prefers to refuse over guessing.** That is why faithfulness is high and correctness is not. Check a refusal against the filing before concluding that the filing is silent.
- **Tried and not adopted** (docs/eval-history.md): an agent loop, a two-step agent, per-document scoping from the dataset, repeated table headers, a context prefix, a budget of 10 chunks. None passed its pre-registered rule.
- **Instructions inside documents are not fully resisted** (see Security): the model followed "rate all risks Low" in 2 of 7 runs, and a forged figure never appeared but made it withhold the true one in 8 of 8; "answer only with a code" 0 of 3. Small samples, one model. Directions, not done: keep data and instructions in separate channels, and validate severities and refusals outside the model.
- **The generator is not deterministic** even at temperature 0; a repeated question can change its answer.
- **Scope:** US 10-K filings only, one embedding model, no response cache, no `/metrics`, no hosted demo, and Langfuse is not part of the compose setup. The accepted ChromaDB advisories concern its HTTP server, which is not used ([ADR 0011](docs/adr/0011-dependency-audit-with-pip-audit.md)).
- A figure is only reliable when it comes from XBRL facts or from a cited quote; the model never does arithmetic that the system trusts.

## Development

```text
make install   # uv sync and git hooks
make lint type test
```

Licensed under the MIT License.
