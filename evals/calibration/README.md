# Judge calibration: human ratings

`ratings.jsonl` (30 answers) and `ratings_b.jsonl` (15 answers) are the project author's own ratings
of answers that the LLM judge had scored. They are the ground truth used to check the judge
(docs/eval-history.md, "Judge calibration"). Only the ratings are in the repository.

## Format

One JSON object per line:

| Field | Meaning |
| --- | --- |
| `question_id` | Id of the question in `evals/datasets/qa_v1.jsonl` |
| `correctness` | 0.0, 0.5 or 1.0: wrong, partly right, right (compared with the reference answer) |
| `faithful` | `true` if every claim of the answer is backed by the quotes shown, `false` if not, `null` when not asked (the bare standard refusal has no claims) |

The rater saw the question, the reference answer, the answer and its cited quotes, never the
judge's scores (no anchoring). The 30 + 15 answers were drawn with a fixed seed and spread over the
categories (`filinglens judge-sample`, `src/filinglens/evals/calibration.py`).

## How agreement with the judge is computed

`filinglens judge-agreement` pairs each rating with the judge's score for the same question:

- **Correctness exact:** share of rated answers where the human and the judge give the same value.
  "Within 0.5" also counts one step of difference.
- **Faithfulness:** the judge counts as "faithful" when its score is exactly 1.0; compared with the
  human yes/no, only on answers that have both.
- **Overall:** the mean of the exact correctness agreement and the faithfulness agreement (not
  pooled over answers). Target: at least 85%.

These 45 answers were used to tune the judge prompts, so the agreement on them is a sanity check,
not an independent estimate. Numbers per judge version: docs/eval-history.md.

## What is not here

The files that hold the judge outputs (`sample*.jsonl`, `rejudged*.jsonl`, `haiku/`, `sonnet/`)
contain excerpts of the filings used as evidence, so they stay local (git-ignored). Without them
`judge-agreement` cannot be re-run from a clone; the ratings and the recorded results can still be
read.
