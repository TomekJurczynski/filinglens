# ADR 0010: release criteria for 1.0.0

Status: accepted by the owner (2026-12-09), written before the first run on the test split

## Context

The spec (docs/01, section 2) set targets for 1.0 as a starting point, to be set again after the
first measurement. The system that ships is rung 1 (per-company retrieval, 6 chunks, `qa_v4` with
facts, citation guard; ADR 0008). Measured on the 80 dev questions:

| Metric | Spec target | Dev result | Target met |
| --- | --- | --- | --- |
| Hit@5 (hybrid_rerank, 67 answerable) | >= 0.95 | 0.754 | no |
| MRR | >= 0.80 | 0.614 | no |
| Answer correctness | >= 0.80 | 0.700 | no |
| Faithfulness (mean fraction of supported claims) | >= 0.95 | 0.941 | no |
| Refusal on questions without an answer | >= 0.90 | 12 of 13 | yes |
| Citations of sources that do not exist | 0 | 0 | yes |

Why (docs/eval-history.md): of the 34 answers below full correctness, 30 miss gold evidence in what
was retrieved (an upper bound for the share caused by retrieval), mostly multi-hop and comparison
questions whose passages do not fit in 6 chunks per company. Tried against fixed rules and not
adopted: the agent loop, the two-step agent, per-document scoping, repeated table headers, a
context prefix and a budget of 10 chunks. Taking the periods from the question instead of from the
dataset cost about 0.06 of correctness (0.762 to 0.700).

## Decision

Release 1.0.0 (a stable API), and say that the spec targets are not met. The release criteria are
the dev results minus a margin for the noise of a small test split:

| Metric on the test split | Criterion | Dev, margin |
| --- | --- | --- |
| Hit@5 | >= 0.65 | 0.754 - 0.10 |
| MRR | >= 0.51 | 0.614 - 0.10 |
| Answer correctness | >= 0.60 | 0.70 - 0.10 |
| Faithfulness (fraction) | >= 0.89 | 0.941 - 0.05 |
| Faithfulness (answers with no unsupported claim) | >= 75% | 85% - 10 points |
| Citations of sources that do not exist | 0 | hard rule |

Refusals are reported as counts, with no threshold: the test split has 17 answerable and 3
unanswerable questions, so a percentage would pretend to a precision it does not have. The report
says "wrongly refused x of 17" and "answered although there is no answer: y of 3" (dev: 0.075 of
answerable, 1 of 13 unanswerable).

**The test run is a sanity check, not a pass/fail gate for tuning.** With 20 questions a 95%
interval is about +-0.2, wider than the margins above. Every metric is reported with its interval
(Wilson interval for shares of yes/no questions, bootstrap over the questions with a fixed
seed for means of fractions; amended by the owner before the run). A result below a criterion is reported as such and
discussed; **nothing in the system is changed after the test result has been seen**.

The run, once, on a clean `main`, when the owner says so (about 0.35 USD):

    uv run filinglens eval-retrieval --split test --final --mode hybrid_rerank
    uv run filinglens eval-answers --split test --final --scoping company --facts --prompt qa_v4

Generator and judge as in the dev runs (gpt-oss-120b; Claude Sonnet, faithfulness prompt v3).
`eval-retrieval` ranks within the documents the dataset names for a question, as in the dev figures.

## Consequences

- 1.0.0 means a stable API and a reproducible system, not that the quality targets were reached.
- The README states the results, the negative results and the open limitations.
- The test split is used once; later changes need a new unseen set to claim an improvement.
