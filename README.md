# FilingLens

[![CI](https://github.com/TomekJurczynski/filinglens/actions/workflows/ci.yml/badge.svg)](https://github.com/TomekJurczynski/filinglens/actions/workflows/ci.yml)
![version](https://img.shields.io/badge/version-1.1.0-blue)
![license](https://img.shields.io/badge/license-MIT-green)

Due diligence briefings and answers from SEC 10-K filings, where every quote is checked by code against the filing it claims to come from. When the filing does not support an answer, the system says so instead of guessing.

Version 1.x means a stable API and a reproducible system, not that every quality target was reached: the first table below shows which were not. Version 1.1.0 changes two retrieval defaults; its gain is small (see "v1.1.0 against rung 1").

## Results

Rung 1 as released in v1.0.0 (the table of the 1.0.0 release; v1.1.0 is compared below): per-company retrieval (6 chunks), prompt `qa_v4` with XBRL facts, citation guard; generator gpt-oss-120b, judged by Claude Sonnet.

<!-- results:start -->
| Metric | Dev (80 questions) | Test (20 questions, used once) | Spec target | Target met (dev / test) |
| --- | --- | --- | --- | --- |
| Hit@5 | 0.754 | 0.82 [0.59, 0.94] | 0.95 | no / no |
| MRR | 0.614 | 0.59 [0.41, 0.77] | 0.80 | no / no |
| Answer correctness | 0.700 | 0.70 [0.53, 0.88] | 0.80 | no / no |
| Faithfulness (fraction of supported claims) | 0.941 | 0.96 [0.89, 1.00] | 0.95 | no / yes |
| Answers with no unsupported claim | 85.1% | 88% [66, 97] | - | - |
| Wrongly refused (answerable questions) | 5 of 67 | 1 of 17 | - | - |
| Refused when there is no answer | 12 of 13 | 3 of 3 | at least 90% | yes / counts only (3 questions) |
| Citations to sources that do not exist, in the answers shown | 0 (guard dropped 13 of 146 quotes) | 0 (guard dropped 4 of 40) | 0 | yes / yes |
<!-- results:end -->

- **Dev** is the 80 questions every decision was made on. **Test** is 20 questions, used once, after the release criteria were written down ([ADR 0010](docs/adr/0010-release-criteria-for-1-0.md)). Test values carry 95% intervals (Wilson for shares, bootstrap for means); with 17-20 questions they are about ±0.2, so the test run is a sanity check, not a proof.
- All release criteria of ADR 0010 were met on the test split. Of the original spec targets, Hit@5, MRR and correctness were not met on either split. Faithfulness 0.96 on test meets the 0.95 target only on paper: its interval reaches 0.89.
- Retrieval metrics rank inside the documents the dataset names for a question; the answer metrics use the company named in the question text, as the product does. Hit@5 and MRR are over the 67 (dev) and 17 (test) answerable questions.
- The judge agreed with 45 human ratings in 90% of the cases, but those ratings were also used to tune the judge prompts, so that number is a sanity check, not an independent estimate ([ratings and method](evals/calibration/README.md)).
- Every number above is generated from `evals/results/` (`scripts/readme_results.py`) and a test checks that it is written in [docs/eval-history.md](docs/eval-history.md), which also holds the negative results.

### v1.1.0 against rung 1, on the held-out set

v1.1.0 blends the reranker order with the RRF order (`RERANK_BLEND=0.3`) and gives the generator 8 chunks per company instead of 6 (`TOP_K_FINAL=8`). Rung 1 (v1.0.0) is `RERANK_BLEND=0` and `TOP_K_FINAL=6`; set those two values to get it back. The comparison ran once on 72 questions written outside the coding session, frozen before any run, under an acceptance rule written down beforehand ([docs/eval-history.md](docs/eval-history.md)). Same generator, prompt, scoping and judge in both runs.

<!-- heldout:start -->
| Metric (72 held-out questions, run once) | Rung 1 (v1.0.0) | v1.1.0 |
| --- | --- | --- |
| Answer correctness | 0.77 [0.68, 0.85] | 0.81 [0.72, 0.88] |
| Answers with no unsupported claim | 94% [85, 98] | 95% [86, 98] |
| Wrongly refused (answerable questions) | 10 of 61 | 9 of 61 |
| Answered when there is no answer | 1 of 11 | 1 of 11 |
| Generator cost per question | $0.00154 | $0.00175 (1.14x) |
| Paired against rung 1 (wins / losses / ties) | - | 5 / 1 / 66, difference in correctness [0.000, 0.076] |
<!-- heldout:end -->

- **The rule was met, the gain is small.** The candidate won 5 questions and lost 1 (66 ties). The 95% interval of the paired difference in correctness starts at 0.000, so the gain is within uncertainty. Faithfulness did not change in any way the data can tell apart. Generator cost per question rose 1.14x.
- **The main known weakness is untouched:** both versions wrongly refuse about 15% of the answerable questions (10 and 9 of 61). Use the table above to judge the size of that problem; v1.1.0 does not fix it.
- The 72 questions are now used. Nothing is tuned on them from here on. The result files contain the question texts and are not in the repository; the table is generated from an aggregates-only file (`evals/summaries/heldout_v2_summary.json`, `scripts/heldout_summary.py`).

![Answer quality by pipeline version, with the test result](docs/assets/answers.svg)

![Retrieval modes](docs/assets/retrieval.svg)

## How it works

![Pipeline: ingest, index, retrieve, generate, citation guard](docs/assets/architecture.svg)

## Quick start

You need Docker (or Python 3.12 with [uv](https://docs.astral.sh/uv/)), a key of a model provider (the default setup uses Groq) and a contact line for SEC EDGAR.

```sh
cp .env.example .env     # set SEC_USER_AGENT ("Your Name you@example.com") and GROQ_API_KEY;
                         # LLM_MODEL is already the model the results were measured with
make up                  # builds the image, then: API http://127.0.0.1:8000, UI http://127.0.0.1:8501
make logs
make down
```

1. Open the UI and add a company by ticker: the 10-K is downloaded from SEC EDGAR and indexed (a few minutes).
2. Ask a question about the company, or build its risk and opportunity briefing. Every claim carries a quote that code has checked.
3. Without Docker: `make install`, then `make api` and `make ui`; filings placed in `data/raw/` (named like `aapl_10-K_2025.html`) are indexed by `make ingest`. The first start downloads the embedding model and the reranker (about 200 MB) from Hugging Face; the Docker image already contains them.

The data folder is mounted from `./data` (`FILINGLENS_DATA_DIR` changes it; the ports are `FILINGLENS_API_PORT` and `FILINGLENS_UI_PORT`). The embedding model and the reranker are inside the image, so a container starts without downloading them. `make e2e` (paid, about 0.02 USD) runs the container setup with the real model. Details: [ADR 0012](docs/adr/0012-container-image.md).

Reports are an analysis aid, not investment advice.

## API

| Endpoint | Purpose |
| --- | --- |
| `POST /ask` | One question about one company: `{"ticker", "question", "mode"}` |
| `POST /report` | Baseline report of one company: `{"ticker", "use_agent": false}` |
| `POST /compare` | Two companies on one aspect: `{"tickers": ["WMT", "COST"], "aspect": "geographic concentration of sales"}` |
| `GET /companies`, `/chunks/{id}`, `/health`, `/ready` | Index and citation lookup |

`/compare` searches each company separately (any fiscal year, relevance gate 0.63), makes one synthesis call, and checks every finding against that company's own evidence: a citation to the other company's chunk is dropped. A company with no relevant evidence gets no findings, and without any evidence no model call is made. The response has `per_company` findings, a `summary`, `periods` (filled by code from the cited chunks) and `dropped_findings`.

Access: with `API_KEY` set, send `X-API-Key` on every request except `/health` and `/ready` (`APP_ENV=prod` requires a key). `RATE_LIMIT` (default `20/minute`, empty = off) limits the POST endpoints per client address and answers 429 with `Retry-After`; it counts in memory, so it holds for one server process.

Every answer carries `X-Cost-USD` and `X-Trace-Id` headers. Each request writes one JSON line to `<DATA_DIR>/traces/<date>.jsonl` (stages, latency, tokens, cost, chunk ids; no texts unless `TRACE_DEBUG`). An optional Langfuse exporter (`LANGFUSE_*` keys, off by default) sends the same traces over HTTPS; it is tested only against a mock, not against a real Langfuse instance.

## Index

```text
make ingest    # index the filings of data/raw/ (named like aapl_10-K_2025.html)
make reindex   # after a change of the embedding model or chunking settings
```

`reindex` builds beside the working index, checks it and only then switches; an interrupted run changes nothing. It refuses to run when an indexed document has no file in `data/raw/` (files uploaded or fetched through the API are not kept). Do not ingest through the API while it runs, and restart the API afterwards if the embedding settings changed.

`/health` says that the process is up; `/ready` answers 503 with the reason (no index, index built with other settings, models failed to load, no `LLM_MODEL`, data folder not writable, empty company).

## Security

Document text is data: it is wrapped in `<document>` blocks that it cannot close, and every citation is checked against the retrieved text. The check proves where a quote comes from, not that it is true, and it cannot force a model to ignore an instruction written in a hostile document. Upload only documents you trust. `make audit` checks the locked dependencies for known vulnerabilities (ADR 0011), and CI scans the container image ([ADR 0013](docs/adr/0013-image-scan-with-trivy.md)).

**Instructions inside documents are not fully resisted** (gpt-oss-120b, small samples, [docs/eval-history.md](docs/eval-history.md)): the model followed "rate all risks Low" in 2 of 7 runs (0 of 5 without the instruction), a forged figure never appeared but made it withhold the true one in 8 of 8 runs, and "answer only with a code" was obeyed in 0 of 3. Review severities and refusals on documents you do not trust.

## Known limitations

- **Wrong or missing answers are mostly retrieval.** On the dev split, 30 of the 34 answers below full correctness miss gold evidence in the retrieved chunks, mostly on multi-hop and comparison questions. On the test split the weakest categories are author-written, comparison and adversarial questions (2 to 5 questions each: a direction, not a finding).
- **About 15% of answerable questions are wrongly refused** (10 and 9 of 61 on the held-out set, for rung 1 and v1.1.0). This is the main known weakness: the relevance threshold and retrieval misses turn a answerable question into a refusal.
- **The system prefers to refuse over guessing.** That is why faithfulness is high and correctness is not. Check a refusal against the filing before concluding that the filing is silent.
- **Deriving the scope from the question costs accuracy:** about 0.06 correctness against taking the documents from the dataset (0.762 to 0.700 on dev).
- **Tried and not adopted** (each against a rule fixed before the run, in docs/eval-history.md): an agent loop, a two-step agent, per-document scoping, repeated table headers, a context prefix, a budget of 10 chunks.
- **Instructions inside documents are not fully resisted** (see Security). Not done: keeping data and instructions in separate channels, and validating severities and refusals outside the model.
- **The generator is not deterministic** even at temperature 0: a repeated question can change its answer.
- **Scope:** US 10-K filings, one embedding model, no response cache, no metrics endpoint, no hosted demo; Langfuse is not part of the compose setup. The accepted ChromaDB advisories concern its HTTP server, which is not used ([ADR 0011](docs/adr/0011-dependency-audit-with-pip-audit.md)).
- A figure is reliable only when it comes from XBRL facts or from a cited quote; the model's own arithmetic is never trusted by the system.

## What I would do next

Each item follows from a recorded result and is a hypothesis to test, not a plan that is known to work. A test split of 20 questions cannot show a gain smaller than about 0.2, so the first step for any of them is a larger unseen question set.

1. **A larger evaluation set.** The test interval is about ±0.2, wider than most of the differences this project measured. Without more questions, no change below that size can be claimed.
2. **Recover part of the 0.06 lost to scope.** Hypothesis: reading the fiscal year and company from the question more reliably closes part of the gap between per-company scopes (0.700) and the dataset's own periods (0.762). Measure on multi-hop and comparison questions, where the gap sits.
3. **More chunks without more distractors.** A budget of 10 chunks raised correctness on 24 questions but failed its rule on faithfulness. Hypothesis: the faithfulness loss comes from weakly relevant chunks, so a cut-off by reranker score instead of by count might keep the gain. Untested.
4. **Severity and refusal checks outside the model.** The injection runs showed the model's rating and willingness to answer can be changed by document text. Hypothesis: rating severity in a separate call that sees only the cited quotes shrinks that effect; the cost is one more call per report.
5. **An independent estimate of the judge.** The 45 ratings were used to tune the judge prompts. Rating a fresh sample of answers the prompts have never seen would give a number that is not a sanity check.
6. **Speculation, no result behind it: a reranker or embedding model trained on this project's own questions.** The retrieval gap is large, but about 100 questions are too few to train on and also to test on without leaking; it would need the larger set from item 1 first.

## Development

```text
make install   # uv sync and git hooks
make lint type test    # about 700 tests; the integration tests that need filings in data/raw/ are skipped without them
make portfolio-charts   # SVG charts from the result files
```

Licensed under the MIT License.
