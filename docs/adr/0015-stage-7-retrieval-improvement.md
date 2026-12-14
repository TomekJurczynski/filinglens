# ADR 0015: stage 7, improving retrieval after 1.0.0

Status: accepted (2026-12-14, by the owner, with H5 added). Stage 7 is outside docs/04-build-plan.md
(AGENTS.md rule 8).

## Context

1.0.0 misses its targets for Hit@5, MRR and correctness. The failure analysis of 2026-12-07 says that
30 of 34 imperfect dev answers are retrieval failures. The funnel of 2026-12-14 (docs/eval-history.md)
shows where the gold evidence dies (mean coverage per question, dev): pool of 15 = 0.60, final context =
0.49 (multi_hop 0.30, comparison 0.21, others 0.62). Of 89 missing gold entries, 51% are never candidates,
21% are cut by the pool and 26% by the reranker. Chunking causes none; no chunk is truncated by the
embedding model (2451 chunks, at most 418 tokens, the limit is 512).

Two facts shape the hypotheses:

- The product already retrieves per company and every company has its own guaranteed slots, so a whole
  company cannot be dropped. What can be dropped is
  a fiscal year: 10 of 16 multi_hop dev questions need two documents (two years) of one company.
- One (company, year) group per retrieval was tried on 2026-12-07 ("rung 2"): correctness equal (0.700),
  faithfulness lower (85.1% to 77.9% binary), within noise. Gold coverage was never measured for it.
  H4 is this idea again, so it has the lowest priority.

## Plan

| Step | Content | Cost | PR |
| --- | --- | --- | --- |
| 7.1 | Stages view and diagnosis script | free | #84 |
| 7.2 | Evidence funnel | free | after #84 |
| 7.3 | Retrieval-only experiment harness (variants by option, one table per run) | free | 1 |
| 7.4 | H2, then H1, then H5 | free | 1 |
| 7.5 | H3, then H4 (lowest priority) | free | 1 |
| 7.6 | Answer run on dev for the surviving configuration | paid, owner's go | 1 |
| 7.7 | Held-out comparison, v1.0.0 against v1.1 | paid, owner's go | 1 |
| 7.8 | Release 1.1.0, README before and after, what did not work | free | 1 |

## Hypotheses (gate 1: retrieval only, dev, no LLM)

Primary metric: mean per-question gold coverage of the final context (the strict test of the funnel: the
quote in a chunk of the named document). The baseline is the current configuration (0.49).

Common pass rule, all four conditions:

1. final coverage over all 67 questions rises by at least **0.05**;
2. paired questions: wins at least **1.5 x** losses, and at least 5 wins;
3. the group "others" (the categories that work) does not fall by more than **0.02**;
4. the context grows by at most **1.2 x** in characters, and the median reranker time per question is at
   most **1.5 s** on the development machine.

| Order | ID | Change | Why, from the funnel | Variants |
| --- | --- | --- | --- | --- |
| 1 | H2 | RRF pool before the reranker larger than 15 | 21% of misses are cut here; one setting | 30, 40 |
| 2 | H1 | candidate lists deeper than 20, on the best pool of H2 | 26 of 45 "no candidate" entries rank 21-100 | 50, 100 |
| 3 | H3 | within one company, at least 2 of the 6 slots per fiscal year when the question is about change over time or names two years | multi_hop needs two years | 2 per year |
| 4 | H4 | a separate retrieval (own candidates) per (company, year) for the same questions, 6 slots in total | the only change that can lift multi_hop candidates | 3 + 3 |
| 5 (run after H1) | H5 | order the pool by a blend of the RRF rank and the reranker rank instead of the reranker alone; final context of 6 or 8 chunks | the reranker takes the coverage from 0.58 (pool) to 0.44 | weight of the RRF rank 0.3, 0.5; size 6, 8 |

Order: cheapest first; each later hypothesis is measured on top of the earlier survivors. A variant that
passes is adopted for the next step; one that fails is recorded as a negative result. H4 runs only if H3
improves multi_hop coverage, and its answer run must be read against the rung 2 result above.

**H5 in detail.** Score of a pooled chunk = w / (60 + RRF rank) + (1 - w) / (60 + reranker rank), with
w in {0.3, 0.5}; w = 0 is today's order. Each weight is measured with a final context of 6 and of 8 chunks
per company. A context of 8 is larger than condition 4 allows, so for the size-8 variants the bar is higher,
fixed now: coverage **+0.08** (not +0.05) and a context of at most **1.4 x**; the other conditions are the
same. The budget of 10 chunks failed an answer run on faithfulness (2026-12-07), so a size-8 survivor must
pass the faithfulness condition of gate 2 like any other.

Order of the runs: H2, H1, H5, H3, H4. H5 is measured on the survivors of H2 and H1, at size 6 first.

Sub-queries use the question text unchanged. No LLM rewriting in this stage.

### Reranker time (measured on the development machine, CPU, 20 dev questions, per company)

| pool | 15 | 30 | 40 | 60 | 100 |
| --- | --- | --- | --- | --- | --- |
| median | 0.36 s | 0.65 s | 0.91 s | 1.43 s | 2.02 s |
| p90 | 0.41 s | 0.79 s | 1.07 s | 1.83 s | 2.47 s |

A comparison question reranks twice. A pool of 40 therefore costs about 1.8 s there: over the limit of
condition 4 for comparison questions, within it for one company. The container was not measured.

### Not covered by H1-H4

The reranker itself loses 26% of the misses, and a larger pool gives it more distractors. If H2 fails for
that reason, the next candidate is another reranker model. That needs a download from Hugging Face and an
own ADR; it is not part of this plan. The two scope misses (q047, q052) are not addressed either.

### Embedding quality of long chunks

The funnel cannot see dilution: the gold quote may sit in a chunk whose embedding is dominated by other
text. A free check for later: for each gold entry, compare the rank of the gold chunk in the vector list
with the rank it would get if the chunk were embedded as windows of about 300 characters (score = best
window). A large gain for many "no candidate" entries would justify a chunking experiment (smaller units
for search, the whole chunk for the model). Run it only if H1 leaves many entries without a candidate.

## Gate 2: answers on dev (paid, only for the surviving configuration)

All 80 dev questions, Sonnet judge v3, one run, compared with the saved rung 1 run. Pass: paired correctness
wins at least 1.5 x losses; faithfulness (fraction) not lower by more than 0.02; wrongly refused not higher
by more than 3 points; generator cost per question at most 1.5 x. Estimated **1.2 USD**, cap 1.5 USD; asked
before the run.

## Held-out evaluation (decides success)

Dev numbers are diagnostics only. The old test split is consumed.

- **File:** `evals/datasets/heldout_v2.jsonl`, the schema of `qa_v1.jsonl` (`QARecord`), ids `q201` and up,
  `split: "test"`, `author` "owner" or "external", gold quotes validated by script against the index.
- **Size and mix (72, fixed before writing):** factual 16, numeric 14, multi_hop 14, comparison 12,
  unanswerable 10, adversarial 6; the three companies of the index, spread evenly. No new filings.
- **Blind:** written by the owner (or a person they name) without looking at the funnel, the diagnosis
  script or the list of failing questions. I do not write or read the questions; the validation script
  prints ids and error types only.
- **Freeze:** the file is committed with its SHA-256 written in this ADR before any run; a test checks the
  hash. Nothing is tuned on it.
- **Run:** v1.0.0 and the v1.1 candidate, once each, same judge, same day. About **2.2 USD**, asked first.
- **Success:** the 95% paired bootstrap interval of the correctness difference lies above 0, with no
  guardrail broken: faithfulness (fraction) not lower by more than 0.03, no citation to a source that does
  not exist, refused-when-no-answer at least 90% (counts reported).
- **Secondary:** final coverage, Hit@5, MRR, each with its interval.
- **What the size can show:** with 72 paired questions the interval is about ±0.10, so a true gain smaller
  than that will probably come out as inconclusive. It is then reported as inconclusive, not as success.

## Consequences

- If no hypothesis passes gate 1, stage 7 ends with a documented negative result and no paid runs.
- The `qa_v1` results stay valid for 1.0.0; 1.1.0 is compared on `heldout_v2` only.
- Writing the 72 questions is the longest step and can start now.
