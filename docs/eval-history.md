# Evaluation history

Every row says which commit, dataset split and models produced it. Result files are in
`evals/results/` (JSON for machines, Markdown for people). All numbers below are on the **dev**
split (80 questions of `qa_v1.jsonl`); the 20 test questions were used once for the final report (see the end).

## Stage 3 baseline (v0.3.0)

Generator `groq/openai/gpt-oss-120b` (no fallback), judge `anthropic/claude-sonnet-5-5`, mode
`hybrid_rerank`, chunks 900/120, k=6, `MIN_RELEVANCE_SCORE` 0.63, prompt `qa_v1`.

| run | file | n | faith. | correct. | refusal acc. | false refusal | cost USD |
|---|---|---|---|---|---|---|---|
| baseline | `..._answers_dev-baseline-v0-rerun` | 80 | 0.954 | 0.506 | 0.675 | 0.388 | 0.62 |
| + XBRL facts (`qa_v2`) | `..._answers_dev-facts-v0` | 80 | 0.928 | 0.550 | 0.700 | 0.358 | 0.77 |

- `dev-baseline-v0-rerun` is the complete baseline: the first run lost 13 of 80 questions to the
  Groq free-tier daily token limit, and those 13 were rerun on the Developer Tier and merged
  (`--resume-from`). Cost of the first part, about 0.52 USD, is included in the 0.62.
- Both runs use one sample per question at the providers' default temperature, so a difference
  of a few questions between two runs is noise. The facts run moved 8 questions down and 11 up;
  do not read the table as "facts help" until the same run is repeated.
- Per category (baseline): factual (correctness 0.60) and unanswerable (12 of 12 correct refusals, 0
  missed) are good. Multi-hop (0.19) and adversarial (0.38) are weak.
- Faithfulness is high because the system refuses rather than guess. Its weakness is not
  hallucination but **refusing answerable questions**: 26 of 67 answerable questions.

### Why answerable questions are refused

`refusal_cause` reads the cause from the stored fields (baseline run, answerable questions):

| cause | count | meaning |
|---|---|---|
| `guard:number` | 13 | citations fine, but a number in the answer is in no cited chunk |
| `guard:quote_not_found` | 5 | every citation of the answer was dropped (quote not found in the chunk) |
| `model` | 8 | the model itself returned `insufficient_evidence` |
| `relevance` | 0 | nothing was blocked by `MIN_RELEVANCE_SCORE` |

So 18 of 26 attributable refusals come from the citation guard, none from the relevance
threshold. By category: multi-hop 6 `guard:number` and 1 `model`; factual 3 `quote_not_found`;
numeric 4 `guard:number`, 2 `quote_not_found`, 2 `model`; comparison 3 `model`; adversarial 3
`guard:number`, 2 `model`.

Adversarial records: for these the right behaviour is to correct the premise or decline the
instruction and say what the filing says, and they are labelled `answerable: true`. A refusal
counts as wrong, so a correct premise correction is lost in two ways:
1. the model corrects the premise but sets `insufficient_evidence` (q029, q074: judge >= 0.5).
   These are listed as `premise_corrections` in the result file, not hidden;
2. the guard removes the correction because it repeats the number of the question while
   rejecting it ("not 75% of $520B": q081, q028), and that number is in no chunk.

### Proposal (not applied): relax the number rule

Today a number in an answer must occur in a chunk the answer **cites** (or in the facts). Of the
21 answers that fail the number rule, **13 would pass if the number were allowed to come from
any chunk retrieved for this query** (`numbers_in_query_evidence`): the model used a correct
number but cited another chunk. The guard still rejects every number that is in no retrieved
chunk, so a made-up number is still caught. The cost of the relaxation: a number could be
attached to a citation that does not contain it.

Two smaller findings from the same data, for the owner to decide separately:

1. `10-Ks` (plural) is counted as the number 10: `\b\d{1,2}-[kq]\b` does not match it. It
   makes q005, q043 and q060 fail the number rule (q043 would not be rescued by the relaxation). Fix: `-[kq]s?`.
2. Numbers copied from the question (q081: 75 and 520) could be treated as not claimed, because
   the answer repeats them to reject them.

None of this is applied: the citation guard is a learning-critical module, and the numbers above
come from 80 questions with one sample each.

## Retrieval (stage 3, 3.7)

Hit@1 / Hit@5 / MRR / Recall@5 on 67 answerable dev questions, chunk size / overlap 120:

| mode | size | hit@1 | hit@5 | mrr | recall@5 |
|---|---|---|---|---|---|
| vector | 600 | 0.284 | 0.604 | 0.411 | 0.460 |
| vector | 900 | 0.299 | 0.634 | 0.435 | 0.488 |
| vector | 1200 | 0.351 | 0.619 | 0.478 | 0.507 |
| hybrid | 600 | 0.321 | 0.701 | 0.480 | 0.515 |
| hybrid | 900 | 0.351 | 0.619 | 0.491 | 0.516 |
| hybrid | 1200 | 0.455 | 0.724 | 0.562 | 0.626 |
| hybrid_rerank | 600 | 0.478 | 0.799 | 0.601 | 0.626 |
| hybrid_rerank | 900 | 0.515 | 0.754 | 0.614 | 0.611 |
| hybrid_rerank | 1200 | 0.515 | 0.784 | 0.630 | 0.676 |

- Search mode: `hybrid_rerank` beats `hybrid` and `vector` at every size (Hit@1 0.515 against
  0.351 at 900). It is the default.
- Chunk size: with `hybrid_rerank` the three sizes are close: Hit@5 is within 0.045 and
  the standard error of a hit rate on 67 questions is about 0.05. 1200 is slightly ahead on MRR
  and Recall@5, 600 on Hit@5. **Decision: keep 900/120.** All answer runs above use it, larger
  chunks make every prompt longer (cost, and on small rate limits the failures seen in the first
  dev run), and the difference is inside the noise. 1200 is the data-favoured alternative if
  recall@5 turns out to matter more than cost; it needs `make reindex` and a repeat of both
  answer runs.

## Price check (before the first full run)

| model | USD per 1M tokens in / out | source | checked |
|---|---|---|---|
| groq/openai/gpt-oss-120b | 0.33 / 0.71 | console.groq.com/docs/models | 2026-12-06 |
| anthropic/claude-sonnet-5-5 | 2.00 / 10.00 | Anthropic pricing page | 2026-12-06 |

Groq limits seen: free tier 8,000 tokens per minute and 200,000 per day; Developer Tier
(2026-12-07) 250,000 tokens per minute, 500,000 requests per day.

## Judge calibration

Not done yet: the 30 answers to rate are in `evals/calibration/sample.jsonl`
(`filinglens judge-rate`, then `filinglens judge-agreement`; target >= 85%). Result:
_pending the owner's ratings_.

## Prompt proposal after the model's own refusals (not applied)

Eight answerable questions were refused by the model itself in the baseline (`qa_v1`). Reading
them against the retrieval results (`hybrid_rerank`, chunks 900):

| question | what happened | cause |
|---|---|---|
| q023, q036, q066, q073, q092 | "the excerpts do not contain ..." (capex, headcount) | retrieval miss: the gold chunk is not in the top 10 (hit@10 = 0 for four, 0.5 for q023). The refusal is honest. |
| q097 | answered Walmart's comp sales, said Costco's are missing, set `insufficient_evidence` | a partial answer flagged as a refusal; Costco's chunk was found only at rank 10 |
| q029, q074 | declined the valuation call / corrected the "zero litigation" premise | adversarial: correct behaviour flagged as a refusal |

So five of eight are not prompt problems; they are recall problems of the retrieval for
questions about a number that sits in one table or one sentence (capex, headcount). Prompt
changes proposed, for `qa_v3` (one prompt, with or without facts):

1. **Corrected false premise (decided):** when a question rests on a premise the excerpts
   contradict, or asks for text the filing does not support, answer with the correction and cite
   the contradicting excerpt; `insufficient_evidence` is false.
2. **Declined advice (q029):** for a buy/sell or valuation call, say that the filing gives no
   such judgement, say what it does say that is relevant (cited), `insufficient_evidence` false.
3. **Partial answers (q097):** `insufficient_evidence` is true only when nothing of the
   question can be answered. Otherwise answer what is supported and name what is missing in the
   answer text.
4. **Not a prompt change, a retrieval one (for stage 4, the agent):** a question with several
   parts (capex of two companies and the plan for next year) should be split into one search per
   part and per company. That is what the agent's `plan` node is for.

Risk of 1 to 3: a model that answers more also answers wrongly more often; faithfulness and
the number of `wrong_answer` outcomes on unanswerable questions (now 0 of 13) must be watched.
Plan for the re-run after the 30 ratings: run A = new number rule with `qa_v1` (isolates the
rule), run B = A plus `qa_v3` (isolates the prompt); both compared with `dev-baseline-v0-rerun`
per question.

## Judge calibration (owner's 30 ratings, 2026-12-07) and judge prompt v2

Ratings of the owner against `judge_*_v1`: overall agreement 81% (target 85%): correctness
exact 70%, within 0.5 100%, faithfulness 93% (n=14). All 9 correctness differences are the judge
being stricter (penalising reference details the question did not ask for: q010, q014, q038,
q058, q061, q099, and q029, q074, q097); never a 1-against-0 contradiction.

**How the agreement is counted.** Correctness: all 30 answers. Faithfulness: only answers the
judge scored (n=14): the 16 refusals of the sample got no faithfulness question, for the human
(`judge-rate` skipped them) and for the judge (`not result.refused`). Overall = mean of exact
correctness agreement and faithfulness agreement (not pooled over answers).

**Why the guard let q074 and q097 through.** Both were refusals written by the model
(`insufficient_evidence: true`) that still stated facts ("Costco is involved in several
lawsuits", Walmart's comp sales 4.3% and 4.8%). In that branch `answer_question` shows the
model's text and strips its citations, and runs neither the quote nor the number check
("nothing to verify"). So a refusal can carry unchecked facts and, because refusals were
skipped, no judge looked at them either. Two changes: the faithfulness judge now also reads
refusals in the model's own words (only the bare standard text is skipped), and `qa_v3` makes
such answers normal answers (`insufficient_evidence: false`) that pass the full guard.
Remaining gap for a later decision: a model refusal that states facts should be checked like an
answer (numbers and at least one valid quote) or reduced to the standard text.

**Judge prompts v2** (rubric in `docs/01-technical-spec.md`, 9.2): explicit scores, examples
with invented companies (not the rated 30), faithfulness against the cited quotes with the
mapping `faithfulness == 1.0` to the binary label, stated by reasoning.

**Re-judge of the same 30 (sanity check only, not a calibration; cost 0.19 USD):**
correctness exact 70% -> 90% (within 0.5: 100%); the three remaining differences are q061, q074
(judge 0.5, owner 1.0) and q097 (judge 0.0, owner 0.5). Faithfulness agreement 93% -> 71%
(n=14): the judge is now stricter than the owner in q010, q022 (the 300-character quote shown
ends before the claim), q034 and q099 (a conclusion and a "did not change" read from "not
material"). No prompt was tuned on these pairs. The number that counts is the agreement on 15
fresh answers from run B.

## Runs A and B on dev (2026-12-07): new number rule and qa_v3

> **Oracle scoping.** Runs A and B (and the qa_v4 baseline further down) retrieved with the
> `periods` recorded in the dataset, i.e. the system was told which documents to read. Their
> numbers are an upper bound for what retrieval scoping can give; the ladder (company and document
> scopes derived from the question text) measures the realistic level.

Judged with the **v2** judge prompts. The baseline (`dev-baseline-v0-rerun`) was judged with v1,
so correctness and faithfulness of the baseline column are NOT comparable with A and B; only A
against B is a like-for-like comparison. Re-judging the 80 baseline answers with v2 (judge calls
only, about 0.5 USD) would give the missing column; not done without approval.

| run | prompt | faith. | corr. all / answered / answerable | refusal acc. | false refusal | missed | cost |
|---|---|---|---|---|---|---|---|
| baseline (judge v1) | qa_v1 | 0.954 | 0.506 / 0.659 / 0.418 | 0.675 | 0.388 | 0.000 | 0.62 |
| baseline (judge v2, re-judged) | qa_v1, old number rule | 0.771 | 0.606 / 0.817 / 0.530 | 0.675 | 0.388 | 0.000 | 0.62 + 0.49 judge |
| A | qa_v1, new number rule | 0.727 | 0.671 / 0.852 / 0.614 | 0.722 | 0.333 | 0.000 | 0.62 |
| B | qa_v3, new number rule | 0.741 | 0.696 / 0.782 / 0.644 | 0.810 | 0.197 | 0.154 | 0.68 |

(A and B each have one error, q019: the model returned invalid JSON twice.)

- Per question: baseline to A: 25 better, 7 worse; A to B: 13 better, 7 worse.
- Refusals by cause: A guard:number 7, quote_not_found 4, model 11; B guard:number 4,
  quote_not_found 3, model 6.
- `number_scope_mismatch` (a number that only another company or fiscal year has): none in A
  or B. Answers whose numbers rest on an uncited chunk: 4 in A, 9 in B.
- Acceptance of qa_v3 (at most 1 additional wrong answer on the 13 unanswerable questions;
  faithfulness not down more than 2 points): faithfulness B against A +1.4 points, passes.
  Wrong answers on unanswerable: 0 in A, **2 in B (q032, q059): the criterion is not met**.
  Neither is a hallucination: q032 says the filing does not disclose the dollar figure and
  gives the 11% digital share (judge correctness 1.0); q059 declines the buy/sell call and
  reports the repurchase price (0.5). The refusal flag is false because qa_v3 asks for the
  declined call or a partial answer to carry `insufficient_evidence=false`, so the metric
  `wrong_answer` (answered an unanswerable question) misreads them. Correctness on the
  unanswerable questions is the same in baseline, A and B (0.962).
- The faithfulness of 0.73 is the stricter v2 definition (support must be in the cited quotes):
  32 of B's answers have an unsupported claim, mostly facts the model states beyond its quotes.

## Agent, first runs on the 15-question dev subset (2026-12-07)

Setup: `agent-run --subset 15` (stratified, includes comparison and multi_hop), gpt-oss-120b,
`min_relevance` 0.63, `min_evidence` 2, no facts block in the answer prompt of the baseline run it
is compared with (run B, qa_v3). Judged with the v2 prompts (cost 0.11 USD).

- Stop reasons over three runs of the same 15 questions: covered 15/15, 14/15 + model_done,
  14/15 + no_progress. Steps per question: 1 step for 11, 2 for 3, 5 for 1; mean cost 0.004 USD.
  Median best cosine 0.76 (min 0.00 where the search returned nothing), so the 0.63 gate is not
  the problem: it almost never rejects. **"covered" is too easy**: a single k=6 search nearly
  always returns two independent chunks, so the agent behaves like the baseline's one search for
  70% of the questions.
- Against run B (same questions, correctness): 2 better (q023, q036), 8 same, 4 worse (q001,
  q002, q018, q025), 1 not comparable (q019, an error in B). Mean correctness 0.43 against
  0.54, faithfulness 0.45 against 0.52 (n=10 and 9). With n=15 and run-to-run noise (q001 was
  answered in one run and a refusal in the next) this is no evidence of a difference either way.
- Why answers were refused (guard notes recorded per run): the model gave no usable answer (an
  invalid JSON on synthesis), the model itself said "insufficient", a quote not found, and one
  answer whose text contained the digits of a chunk id (q005: the model wrote the id into the
  answer, and the number check then read its digits as claims).
- q025 (unanswerable) was answered by the agent and refused by B: the unit "covered" does not
  mean the evidence answers the question.
- AAPL report: covered after 5-7 steps, 0.025-0.031 USD. Four findings dropped per run; the
  reasons: 3 of 4 cite only the `facts` pseudo-chunk (`unknown_chunk [facts]`: the guard accepts
  numbers from the XBRL block but a citation must be a document chunk), and 2 contain numbers the
  model calculated itself (68,208 + 9,906 = 78,114: correctly caught). So the guard works; the
  report prompt invites citing `facts`, which can never verify.
- One earlier AAPL run returned an empty report (no_progress after 2 steps, the model's calls
  found nothing). Now: after a step that found nothing the plan's own untried query goes first,
  a failed plan is retried once, and an empty report says why (no evidence / findings removed
  by the guard / model failures) instead of "0 risk findings".

## Judge v3 (2026-12-07): evidence, claim types, and the qa_v3 acceptance record

Owner's rating of the fresh sample b (15 answers from run B) against `judge_faithfulness_v2`:
correctness exact 93%, within 0.5 100%; faithfulness 71% (n=14), overall 82% (target 85%). The
four faithfulness differences were all the judge being stricter: q027 (an absence claim, 0.00),
q068 (a detail in the cited chunk beyond the truncated quote the owner was shown, 0.60), q081
(0.80) and q100 (0.57), where every factual claim is supported and the answer only adds
evaluative phrasing. Two causes: the human saw a quote string, the judge a different view than
the human; and the judge treated evaluative phrases as claims.

`judge_faithfulness_v3` (spec 9.2): the judge reads the full text of the cited chunks, all other
chunks retrieved for the query and the facts block; the rating tool (`judge-rate`) shows the same
cited chunk text. Claims are factual (numbers, names, dates, legal status, events, scope, causes,
absences) or interpretations. Interpretations that restate the direction of supported facts do
not lower the score and are counted separately (`interpretations`, "interpretation beyond
evidence"); one that adds a fact or reverses the evidence is an unsupported claim. An absence
claim is supported when no retrieved chunk contains the thing; a false one is caught by
correctness. Binary label: faithful = no unsupported factual claim (`faithfulness == 1.0`); the
fraction stays as a secondary figure. Results now store `evidence` per answer (chunk label, full
text, cited or not); older results get it by retrieving again with the local models (a cited quote
that is no longer found is reported).

The 45 rated answers (30 + 15) were used to tune this prompt. The agreement measured on them is
a sanity check, **not an independent estimate**; the independent estimate comes from the 15 agent
answers the owner rates later.

**qa_v3 acceptance, as recorded.** The literal criterion (at most one additional wrong answer on
the 13 unanswerable questions; faithfulness not down by more than 2 points) was **missed** on the
first part: 2 additional wrong answers (q032, q059) against 0 in run A. Both cases were read:
they are partial answers (q032 says the filing does not disclose the dollar figure and gives the
11% digital share; q059 declines the buy/sell call and reports the repurchase price), not
hallucinations. The owner decided to keep qa_v3. The metric is reported both ways from now on:
`wrong_answer` as defined (an answer where a refusal was due) and the correctness the judge gives
on the unanswerable questions.

### Judge v3: re-judging the 45 rated answers and re-scoring the runs (2026-12-07)

> Re-scored runs A and B use oracle scopes too (see the note under "Runs A and B").

**Agreement with the owner's ratings** (judge v3, evidence re-retrieved; cost 0.37 + 0.22 USD).
These 45 answers were used to tune the prompt, so this is a sanity check, not an independent
estimate:

| sample | correctness exact | within 0.5 | faithfulness | overall | differences |
|---|---|---|---|---|---|
| first 30 | 93% (was 70% with v1, 90% with v2) | 100% | 86% (n=14; v2: 71%) | 90% | q050 (human not faithful, judge 1.00), q099 (human faithful, judge 0.80); correctness: q074 (judge 0.5, human 1.0), q097 (judge 0.0, human 0.5) |
| sample b (15) | 93% | 100% | 87% (n=15; v2: 71%) | 90% | q023, q036 (human not faithful, judge 1.00: the false absence claims the owner flagged); q100 correctness (judge 0.0, human 0.5) |

q023 and q036 are the cases where the judge is now more lenient than the owner. Both answers say
that the filing does not state something the filing does contain. Under the v3 rule an absence
claim is supported when none of the retrieved evidence contains the thing, so the judge accepts
them and the error is left to correctness (and to the prompt rule added with qa_v4: say "the
retrieved excerpts do not contain X", never "the filing does not disclose X").

**Baseline, A and B re-scored with judge v3** (judge calls only, no regeneration; the evidence
was retrieved again with the local models and every cited quote was found again; judge cost 0.92,
1.01 and 1.08 USD). All three columns now have the same judge:

| run | faithfulness (fraction / binary "no unsupported claim") | correctness all / answered / answerable | refusal acc. | false refusal | missed | answers with interpretation beyond evidence |
|---|---|---|---|---|---|---|
| baseline (qa_v1, old number rule) | 0.962 / 87% (n=62) | 0.613 / 0.829 / 0.537 | 0.675 | 0.388 | 0.000 | 6 |
| A (qa_v1, new number rule) | 0.933 / 79% (n=68) | 0.665 / 0.841 / 0.606 | 0.722 | 0.333 | 0.000 | 6 |
| B (qa_v3) | 0.940 / 82% (n=72) | 0.703 / 0.791 / 0.652 | 0.810 | 0.197 | 0.154 | 11 |

On the 13 unanswerable questions: wrong_answer (answered where a refusal was due) 0 in the
baseline, 0 in A, 2 in B (q032, q059: partial answers); the judge's correctness on those 13 is
1.000, 0.962 and 0.962. Both views are reported from now on. Faithfulness fell against the v1
baseline column (0.954) because the judge is now stricter about claims beyond the evidence, but
it rose against v2 (0.727 / 0.741) because evaluative phrases no longer count. Run B is the best
of the three on correctness (+9 points over the baseline overall) and refusal accuracy.

## Agent with verified answered verdicts, 32 dev questions (2026-12-07)

Stop rule: `covered` = independent evidence (reports 2 per area, questions 1 per sub-question)
AND the model's per-unit verdict "answered" with chunk ids that the code verified (exist, passed
the relevance gate, right company and fiscal year; `facts` accepted when the facts block covers
the unit's year) AND at least one reflect. The model's "done" flag was removed. Subset: all 16
multi_hop and 8 comparison dev questions plus 8 simple ones (2 each of factual, numeric,
unanswerable, adversarial): 32 questions, not 25. Judge v3, generator gpt-oss-120b, compared with
run B re-scored with the same judge (`evals/agent/subset32_run*.json`).

| | run 1 (verdicts) | run 2 (+ facts can answer a unit) | run B, same ids |
|---|---|---|---|
| correctness mean (n=31) | 0.516 | 0.403 | 0.516 |
| per question vs B | 6 better, 17 same, 8 worse | 5 better, 17 same, 9 worse | |
| faithful, no unsupported factual claim | 65% (n=26) | 48% (n=25) | 74% (n=27) |
| refusals | 7 | 8 | 10 |
| stop reasons | covered 10, no_progress 14, steps 8 | covered 8, no_progress 18, steps 6 | |
| steps | 1 step: 6 questions; 12 steps: 8 | 1 step: 7; 12 steps: 6 | |
| mean cost per question | 0.0187 USD | 0.0189 USD | about 0.008 |

**The agent does not beat the baseline.** Its correctness is equal (run 1) or lower (run 2) at
more than twice the cost, and its faithfulness is lower. The first 15-question inspection (about
0.004 USD, "covered" in one step) was misleading in the other direction: the old stop rule
stopped at once; the new one goes on.

Why it does not stop: in run 2 the model returned 312 verdicts "not answered", 83 "answered"
that the code accepted and 3 that it rejected (bad ids). So the verification is not what blocks;
the model is strict, and the plan splits a question into many units (a revenue-and-operating-
income question over two years becomes four units), each of which must be answered. 18 of 32
runs ended in `no_progress`, i.e. the searches ran out of new chunks before every unit was
answered.

**Run-to-run noise** (10 questions, 3 runs each, same code): the judge's correctness changed for
8 of 10 questions, the refusal flag for 3, the stop reason for 4. Differences of one or two
questions between two runs on 32 questions are noise; only the aggregates above mean anything,
and even they move by 0.1 between two runs of the same system.

## Pre-registered comparison: the ladder (decided 2026-12-07, before any ladder run)

Rungs, all with the same generator (gpt-oss-120b), the same facts block, the same answer prompt
`qa_v4` and the same guard, judged by the same judge (judge v3) on the same 80 dev questions:

1. **baseline**: one retrieval group per company named in the question (any fiscal year;
   `eval-answers --scoping company`), `qa_v4` with the facts block, facts citations, derived
   values and the full guard on refusals. The groups come from the question text, not from the
   dataset record (the stage 3 runs used the record's periods: an oracle, see below).
2. **baseline + per-document retrieval** (`--scoping document`): code (no LLM) splits the question into company x
   fiscal-year document groups (from the companies named in the question and the indexed fiscal
   years; a question that names no year uses the latest year of each company; a question that
   compares years uses each named year), retrieves k chunks per group, merges them, then the
   normal answer prompt.
3. **two-step agent**: one broad pass (a fixed number of searches planned from the question,
   coarse sub-questions with the fiscal year as an attribute, not as a separate unit), then one
   gap-filling pass for the sub-questions that the first pass left without a verified answer;
   no loop up to 12 steps.

**Acceptance rule for adopting the agent (rung 3), fixed now:** against rung 2, on the same 80
questions with the same judge, ALL of:

- paired per-question correctness: wins >= 1.5 x losses (a win is a higher judge correctness
  score for the agent on the same question, a loss a lower one; ties are not counted);
- faithfulness (the binary share "no unsupported factual claim") not lower by more than 3
  percentage points;
- cost per question (generator, USD) at most 3 x that of rung 2.

If any condition fails, ADR 0008 records the negative result and the product is the best rung;
the agent stays as a documented experiment. Rung 2 is compared with rung 1 with the same paired
counts, reported but not gated. Differences of 1 or 2 questions are noise (see the run-to-run
noise above: correctness changed for 8 of 10 questions between runs of the same system).

## Judge spend ledger (Anthropic, USD, this stage)

| step | USD |
|---|---|
| judge v3: 45 rated answers (30 + 15) | 0.59 |
| judge v3: baseline, A, B re-scored | 3.01 |
| agent runs with judging: 32 questions x 2 (0.77 + 0.73), 10 questions x 2 (0.23 + 0.28) | 2.01 |
| generator variance test, 10 questions x 4 runs with judging | 0.66 |
| new baseline qa_v4, 80 dev questions, oracle scopes | 1.19 |
| ladder rung 1 (company scopes), 80 dev questions | 1.12 |
| ladder rung 2 (document scopes), 80 dev questions (8 cache hits) | 1.17 |
| Haiku calibration, 45 rated answers (Sonnet: 0.59) | 0.04 |
| two-step agent, gate 1, 24 questions (1 cache hit) | 0.41 |
| context prefix (b), 80 dev questions, company scopes (14 cache hits) | 1.02 |
| evidence budget 10, gate 1, 24 questions (3 cache hits) | 0.46 |
| **total so far (v3 era)** | **11.67** |

The ladder runs (rungs 1 and 2, about 1.2 each) stopped at the first judge call: the Anthropic
credit balance was exhausted again (no money was spent on them).

(Earlier judge spend with v1 and v2 prompts is not in this table.) A step that would add more
than 3 USD of judge spend in one go needs the owner's approval first.

## Generator variance: seed and reasoning effort (2026-12-07)

Question: does Groq honour a seed at temperature 0 for gpt-oss-120b, and does a setting reduce
run-to-run variance? Two runs of the same 5 dev questions per setting (no judge), `qa_v4` with
facts; `LLM_SEED` and `LLM_REASONING_EFFORT` are now optional settings (not set by default):

| setting | identical answer text | same refusal flag | same citations | generator cost / question |
|---|---|---|---|---|
| default (temperature 0) | 0/5 | 5/5 | 2/5 | 0.00195 |
| seed 1 | 1/5 | 5/5 | 3/5 | 0.00220 |
| reasoning effort low | 2/5 | 5/5 | 4/5 | 0.00153 |
| seed 1 + low | 2/5 | 4/5 | 2/5 | 0.00154 |

Groq does **not** make the output deterministic with a seed (1 of 5 identical). On the 10 noise
questions, two runs per setting, with the judge:

| setting | mean correctness | faithful (binary) | generator cost / question | correctness changed between the 2 runs | refusal flag changed | identical text |
|---|---|---|---|---|---|---|
| default | 0.700 | 89% | 0.00231 | 0 / 10 | 0 / 10 | 1 / 10 |
| low effort | 0.550 | 87% | 0.00155 | 2 / 10 | 1 / 10 | 3 / 10 |

Low reasoning effort is a third cheaper but lower in correctness (0.55 against 0.70) and does not
reduce variance in what matters; **nothing was adopted**. The text of the answers varies from run
to run, but for the one-call baseline the judged correctness and the refusal flag are stable (0
of 10 changed). The large run-to-run noise measured for the agent (8 of 10 changed) therefore comes
from its multi-step loop, not from the generator alone. Sample sizes are 5 and 10: treat the
differences as indicative.

## New baseline: qa_v4 + facts + derived values + full guard on refusals (2026-12-07)

80 dev questions, gpt-oss-120b, judge v3, **oracle scopes** (retrieval scoped with the periods
written in the dataset record, as in runs A and B); generator 0.14 USD, judge 1.19 USD.

| run | faithfulness (fraction / binary) | correctness all / answered / answerable | refusal acc. | false refusal | missed | wrong_answer on unanswerable | correctness on unanswerable | interpretations beyond evidence | errors |
|---|---|---|---|---|---|---|---|---|---|
| B (qa_v3), judge v3 | 0.940 / 82% (n=72) | 0.703 / 0.791 / 0.652 | 0.810 | 0.197 | 0.154 | 2 | 0.962 | 11 | 1 |
| **qa_v4 + C + D** | 0.958 / 84% (n=64) | 0.762 / 0.803 / 0.724 | 0.900 | 0.104 | 0.077 | 1 (q059) | 0.962 | 7 | 0 |

Paired against B (same questions, same judge): 9 wins, 3 losses, 67 ties. False refusals halved
(0.197 to 0.104), refusal accuracy 0.81 to 0.90; faithfulness not lower. Refusals of answerable
questions by cause: no_citations 3, number 3, quote_not_found 1 (the "model" cause no longer
exists: a refusal in the model's own words either keeps a valid citation or becomes the standard
text, so it is counted under the guard rule). `number_scope_mismatch`: 1 (q047, "939" warehouses
found only in Costco chunks that the answer did not cite, the answer is correct, judge 1.0).

**What the oracle scopes mean for every number above.** Runs A, B and this one retrieve k chunks
per (company, fiscal year) of the record's `periods`: the system is told which documents to read.
The product does not know that. A fair ladder derives the scopes from the question text
(`core/scoping.py`, `eval-answers --scoping company|document`); the ladder in the pre-registered
section is run that way. The oracle numbers stay as a reference (an upper bound for retrieval
scoping).

## The ladder, rungs 1 and 2 (2026-12-07, derived scopes, judge v3 = Sonnet)

80 dev questions, gpt-oss-120b, `qa_v4` + facts + derived values + full guard on refusals; the
only difference between the rows is how retrieval is scoped (`core/scoping.py`, from the question
text and the indexed years, not from the dataset record). Generator 0.13-0.14 USD per run.

| run | correctness | faithfulness (fraction) | binary faithful | refusal acc. | false refusal | missed refusal | wrong answers |
|---|---|---|---|---|---|---|---|
| oracle scopes (reference, upper bound) | 0.762 | 0.958 | 84.4% (n=64) | 0.900 | 0.104 | 0.077 | 1 |
| rung 1: company scopes | 0.700 | 0.941 | 85.1% (n=67) | 0.925 | 0.075 | 0.077 | 1 |
| rung 2: document scopes | 0.700 | 0.924 | 77.9% (n=68) | 0.875 | 0.119 | 0.154 | 2 |

Paired per-question correctness (win = higher score in the second run, ties not counted):

| comparison | wins | losses | ties |
|---|---|---|---|
| rung 1 vs oracle | 4 | 15 | 61 |
| rung 2 vs oracle | 4 | 11 | 65 |
| rung 2 vs rung 1 | 7 | 6 | 67 |

What it says. (1) Taking the oracle away costs about 0.06 correctness, concentrated in multi_hop
(0.375 company scopes) and comparison (0.31): the realistic baseline is 0.70, not 0.76. (2) The
per-document rung does not beat per-company scoping on aggregate: correctness is equal, 7 wins and
6 losses is noise, the binary faithfulness is 7 points lower and the missed-refusal rate doubled
(0.077 to 0.154, two unanswerable questions answered). It helps multi_hop slightly (0.375 to 0.406)
and comparison (0.31 to 0.375) and lowers the refusal accuracy of numeric questions (0.94 to 0.81). Within the run-to-run
noise measured above, rung 2 is not shown to be better than rung 1. (3) Cost per question
(generator) is the same, 0.0016-0.0017 USD; the judge dominates (0.014-0.015 USD per question).
No judge error, no budget stop, no credit stop in either run.

Reference for the pre-registered rule: the agent (rung 3) must beat **rung 2** (0.700, 77.9%,
0.0017 USD per question for generation) on the same 80 questions with wins >= 1.5 x losses.

### Haiku as judge, calibration on the 45 rated answers (judge v3 prompt, cap 0.5 USD)

| judge | correctness exact (30 / 15) | faithfulness (n=14 / 15) | overall (30 / 15) | cost |
|---|---|---|---|---|
| Sonnet 5.5 | 93% / 93% | 86% / 87% | 90% / 90% | 0.59 USD |
| Haiku 5.5 | 97% / 80% | 79% / 80% | 88% / 80% | 0.037 USD |

Haiku is about 16 times cheaper. Correctness agreement is similar in the first set and worse in
the second (three halves scored 0 or 1); faithfulness agreement is 7 points lower over the 29
answers (23 against 25 matches; the gap is two answers, so small-sample noise is possible) and
its errors go both ways (3 too lenient, 3 too strict). The rule "within about 5 points" is not met
on faithfulness, so Haiku is not proposed for iteration; the default judge stays Sonnet. Same
caveat as before: these 45 answers were used to tune the prompt.

## Pre-registered: the two-step agent (rung 3), decided 2026-12-07 before any run

This section replaces the acceptance rule of the ladder section above (which named rung 2 as the
reference; rung 2 turned out no better than rung 1, see the ladder results). Written and committed
before the first run of the agent.

**Design (minimal, no loop).** Step 1: one LLM call splits the question into at most 4
sub-questions, each tagged with a company and a fiscal year. Code validates the tags against the
indexed documents (`core/scoping.py`); an unknown company drops the sub-question, a fiscal year
that is not indexed for the company becomes "any year"; tags are never trusted. A company that the
question names explicitly but no sub-question covers gets the original question as an extra
sub-question. Step 2: code retrieves per sub-question (hybrid_rerank, k chunks per sub-question,
scoped to its company and year), merges the evidence by chunk_id, and ONE synthesis call writes
the answer with the existing prompt (`qa_v4`, facts block) and citation guard. If decomposition
yields nothing valid (or the call fails), the question takes the rung 1 path. Recorded per
question: sub-questions with the chunk ids each retrieved, number of LLM calls, tokens, cost.

**Reference = rung 1** (per-company scopes, 0.700 correctness, 85.1% binary faithfulness on the
80 dev questions), same 80 questions, same judge (Sonnet, rubric v3, cached). Rung 2 is reported
too but is not the bar.

- **Gate 1**: run only the dev questions of the categories multi_hop and comparison (24
  questions). Go on to the full 80 only if paired correctness wins >= 1.5 x losses on those
  (ties not counted).
- **Full run (80 dev questions)**, all of: paired wins >= 1.5 x losses; binary faithfulness not
  lower than rung 1 by more than 3 percentage points; generator cost per question (decomposition
  plus synthesis) at most 3 x that of rung 1.
- Otherwise ADR 0008 records the negative result: rung 1 is the product, the agent stays a
  documented experiment. ADR 0008 is written whatever the outcome.
- Budget: judge cap 1.5 USD per command; the full 80 is not run without the owner's go after gate 1.
- Differences of 1-2 questions are noise (see the noise study above).

## Two-step agent, gate 1 (2026-12-07): the rule fails

24 dev questions (16 multi_hop, 8 comparison), gpt-oss-120b, `qa_v4`, company-scope fallback,
judge v3 (Sonnet). Generator 0.059 USD, judge 0.41 USD. Reference: rung 1 on the same 24.

| | rung 1 | rung 2 | two-step |
|---|---|---|---|
| correctness | 0.354 | 0.396 | 0.396 |
| binary faithfulness | 77.3% (n=22) | 61.9% (n=21) | 76.2% (n=21) |
| refusals (of 24) | 3 | 4 | 4 |
| generator cost per question (USD) | 0.0018 | 0.0021 | 0.0025 |

Paired correctness: two-step vs rung 1 **4 wins / 3 losses / 17 ties** (needed >= 1.5 x losses, so
at least 5 wins against 3 losses): gate 1 is **not passed**. Two-step vs rung 2: 6 / 7 / 11.
Wins: q018 (0 to 1), q023, q057, q097 (0 to 1); losses: q061, q099 (1 to 0, a refusal), q100.

How the decomposition behaved: 16 of 24 questions got 2 sub-questions, 7 got 1, 1 got 4 (mean
1.8); the code dropped or repaired no tag and no question fell back to rung 1. The model splits
rarely and mostly by company, so the second step rarely retrieves anything the per-company
retrieval does not. Cost per question is 1.4 x rung 1 (two calls, about 4,800 prompt tokens).

The full 80 are not run. Per the pre-registered rule the outcome is recorded in ADR 0008: rung 1
is the product and the agent stays a documented experiment.

## Pre-registered: chunking hypotheses, retrieval only (decided 2026-12-07, before any run)

Why: after the agent line was closed (ADR 0008) the weakest categories of the product (rung 1) are
multi_hop (0.375 correctness) and comparison (0.31); retrieval Hit@5 for the same categories was
0.53 and 0.50. The cheapest hypotheses are in the chunks themselves. No judge and no generation:
retrieval metrics only (local models, no network, no cost).

Variants, all with the same embedding model, chunk size 900 and overlap 120:

- **baseline**: the current index.
- **(a) table headers**: a chunk that starts inside a table after its header rows gets the header
  rows put in front of its text. The header is the run of leading rows (at most 3, at most 300
  characters) with no number other than a year. Stored chunk text changes (longer), so the
  chunk text that the guard, BM25 and the reranker see contains the header; chunk ids do NOT
  change (they come from company, document, location of the new content and the index in the
  unit; the header is added after splitting).
- **(b) context prefix**: the text that is EMBEDDED starts with "company | document | section".
  The stored chunk text (quotes, guard, BM25, reranker) and the chunk ids are unchanged. The query
  is embedded as it is.
- **(a)+(b)**.

Gold chunks: derived from the dataset quotes at evaluation time (`evals/gold.py`), so nothing is
edited by hand and nothing is stored: with (a) the set of chunks that contain a quote is
recomputed from the new chunk texts. Only the chunk text, not the ids, differs between variants.

Metric: per-document Hit@5, MRR and Recall@5 on the 67 dev questions with evidence (`eval-retrieval
--split dev`, ranking depth 15), in the product mode `hybrid_rerank` (the other two modes are
reported too), overall and for multi_hop + comparison together (24 questions). The dev split only.

**Acceptance rule, fixed now:** a variant is accepted only if, in `hybrid_rerank`, Hit@5 of
multi_hop + comparison improves by >= 0.05 over the baseline AND overall Hit@5 is not worse than
the baseline by more than 0.02. The standard error of Hit@5 is about 0.05 at this sample size,
so a variant that clears the rule is a candidate, not proof; per-question wins and losses are
reported next to it. If a variant clears the rule, the owner is asked before any judge run
(budget about 1.2 USD); if none does, the chunking hypotheses are recorded as negative results and
the code stays behind its flags (off by default).

## Chunking hypotheses, retrieval results (2026-12-07)

67 dev questions with evidence, per-document ranking depth 15, bge-small, chunk 900/120, no LLM,
no cost. Four indexes built from the same six filings (`data/experiments/chunk_*`, local); the
baseline rebuilt with the same code reproduces the stage 3 numbers exactly (vector 0.634 / 0.435,
hybrid 0.619 / 0.491, hybrid_rerank 0.754 / 0.614 for Hit@5 / MRR). All four have 2451 chunks and
the same chunk ids. Variant (a) changed the stored text of 307 chunks (mean length 745 to 756
characters); variant (b) changed no stored text.

`hybrid_rerank` (the product mode), Hit@5 / MRR / Recall@5:

| variant | overall (n=67) | multi_hop + comparison (n=24) | per-question Hit@5 vs baseline (all / mh+cmp) |
|---|---|---|---|
| baseline | 0.754 / 0.614 / 0.611 | 0.521 / 0.342 / 0.411 | - |
| (a) table headers | 0.754 / 0.619 / 0.611 | 0.521 / 0.327 / 0.411 | 0 wins, 0 losses |
| (b) context prefix | **0.836** / 0.641 / 0.701 | **0.708** / 0.439 / 0.578 | 9 wins, 1 loss / 7 wins, 0 losses |
| (a)+(b) | **0.836** / 0.639 / 0.686 | **0.708** / 0.435 / 0.578 | 8 wins, 0 losses / 7 wins, 0 losses |

The other modes, Hit@5 overall / multi_hop + comparison: vector baseline 0.634 / 0.396, (a) 0.619 /
0.396, (b) 0.769 / 0.688, (a)+(b) 0.769 / 0.688; hybrid baseline 0.619 / 0.479, (a) 0.634 / 0.479,
(b) 0.709 / 0.562, (a)+(b) 0.716 / 0.583.

**Against the pre-registered rule** (multi_hop + comparison Hit@5 up by >= 0.05, overall not down
by more than 0.02, in `hybrid_rerank`): **(b) clears it** (+0.187 and +0.082), as does (a)+(b);
**(a) does not** (0.000 and 0.000). The standard error of Hit@5 is about 0.05, but the paired
result is 7 wins and 0 losses on the 24 questions, and the gain shows in all three modes, so it is
unlikely to be noise. (a) moved nothing: 307 chunks changed, but the questions it was meant for do
not reach the cut-off 5 because of a missing header; (a)+(b) adds nothing over (b). The likely
reason for (b): the section, company and document name give each chunk context that a bare
paragraph or a table row lacks, which matters most for questions that need several parts of a
filing. This is an explanation, not a measured fact.

Consequences: the stored chunk text and the chunk ids are the same in (b), so quotes, the citation
guard, BM25 and the reranker are unaffected, but the embeddings differ, so adopting (b) means a
re-index (`make reindex`) and recording the prefix in the index manifest (a later increment, not
done here: the code is behind `--context-prefix` and `--table-headers` on `filinglens ingest`, both
off by default, and the product index is unchanged). Answer quality with (b) has NOT been measured;
a judge run (about 1.2 USD) needs the owner's approval.

## Pre-registered: context prefix (b), relevance threshold and the answer run (decided 2026-12-07, before both)

**Step 1, threshold (no LLM, no cost).** `MIN_RELEVANCE_SCORE` 0.63 was calibrated on embeddings
without the prefix (gap between off-topic questions, 0.48-0.56, and on-topic ones, from 0.71). The
prefix changes the cosine distribution. `scripts/relevance_distribution.py` computes the best
vector cosine (per company, as the product retrieves, `hybrid_rerank`, k=6, maximum over the
question's companies) for three groups, on the production index and on the (b) index:
12 fixed off-topic questions (listed in the script, written before the measurement), the 67
answerable dev questions and the 13 on-topic unanswerable dev questions of qa_v1. Rule:

- 0.63 is kept if on the (b) index every off-topic question is below 0.63 and every answerable
  dev question is at or above 0.63.
- Otherwise, if a gap exists (maximum off-topic below the lowest answerable question), the
  threshold for the (b) run is the midpoint of the gap rounded to 0.01, set for that run only and
  recorded in its result (the reference run used 0.63; the gate hardly touches answerable
  questions, so the comparison stays fair, and the count of answerable questions below each
  threshold is reported).
- If the groups overlap (an off-topic question is not below every answerable one), the judge is
  NOT run: the problem is reported to the owner.

**Step 2, answers.** Index of (b) separate from the production index (`data/experiments/chunk_b`),
`eval-answers --split dev --facts --prompt qa_v4 --scoping company`, judge Sonnet, rubric v3,
cached; judge cap 1.5 USD (if credit runs out: stop and report the saved count). Reference: rung 1
(`2026-12-07_a13a6f8_answers_dev-qa-v4-company-scopes`). **(b) is accepted if all of:** paired
correctness wins >= 1.5 x losses against rung 1; binary faithfulness not lower than rung 1 (85.1%)
by more than 3 points; false-refusal rate and missed-refusal rate each not worse than rung 1
(0.075 and 0.077) by more than 3 points. Otherwise the retrieval gain is recorded as not
translating to answers (negative result) and (b) stays behind its flag. Differences of 1-2
questions are noise.

## Context prefix (b): threshold check and answer run (2026-12-07)

**Step 1, relevance threshold** (`scripts/relevance_distribution.py`, no LLM; best vector cosine,
hybrid_rerank, k=6, maximum over the question's companies):

| group | n | production index: min / p10 / median / max | (b) index: min / p10 / median / max |
|---|---|---|---|
| off-topic (12 fixed questions) | 12 | 0.432 / 0.476 / 0.549 / 0.600 | 0.438 / 0.445 / 0.540 / 0.607 |
| answerable dev | 67 | 0.663 / 0.699 / 0.763 / 0.840 | 0.672 / 0.730 / 0.787 / 0.884 |
| on-topic unanswerable dev | 13 | 0.684 / 0.698 / 0.746 / 0.800 | 0.711 / 0.713 / 0.779 / 0.809 |

The prefix raises the answerable and unanswerable questions by about 0.02-0.03 and the top of the
off-topic group by 0.007: the gap between the highest off-topic question and the lowest answerable
one stays about the same (0.063 before, 0.065 after). By the pre-registered rule 0.63 is kept:
every off-topic question is below it (maximum 0.607) and every answerable dev question is above
it (minimum 0.672). The margin is narrow on both sides, and the two highest off-topic questions
under both indexes are the ones that name a company ("Which song does Walmart's CEO sing in the
shower?", "What is Apple's favourite pizza topping?"): a company name alone brings the cosine close
to the threshold. The original calibration (off-topic 0.48-0.56) used a different, easier set; this
set is stricter and the margin to 0.63 is 0.023 (b) against 0.030.

**Step 2, answers** (80 dev questions, company scopes, `qa_v4` + facts, Sonnet judge v3, 0.63;
generator 0.124 USD, judge 1.02 USD, no stop):

| | rung 1 | (b) context prefix |
|---|---|---|
| correctness | 0.700 | 0.700 |
| binary faithfulness | 85.1% (n=67) | 85.9% (n=64) |
| faithfulness (fraction) | 0.941 | 0.947 |
| false-refusal rate | 0.075 | **0.119** |
| missed-refusal rate | 0.077 | 0.077 |
| refusal accuracy | 0.925 | 0.887 |
| citation validity | 0.911 | 0.879 |

Paired correctness against rung 1: **6 wins / 5 losses / 69 ties** (needed wins >= 1.5 x losses,
so at least 8 against 5). The false-refusal rate is 4.4 points worse (limit 3 points). Five more
answerable questions were refused (8 against 5): q018, q019, q038, q081 and q088 changed from a
correct answer to a refusal, q005 and q092 went the other way; refusal causes under (b): guard
no_citations 3, guard number 2, guard quote_not_found 3.

**Decision per the pre-registered rule: (b) is not accepted.** Two of its three conditions fail
(paired wins, false-refusal rate); faithfulness and missed refusals pass. The retrieval gain
(Hit@5 0.754 to 0.836 overall, 0.521 to 0.708 on multi_hop + comparison) does NOT translate to
answer correctness (0.700 both) and slightly raises refusals. The index with the prefix stays
behind `--context-prefix` and is not adopted; the production index is unchanged. Possible reasons
(not tested): the extra chunks the prefix brings are not the ones the model cites, and more of
the model's answers fail the citation guard on them.

Note on the threshold (owner's decision, 2026-12-07): 0.63 stays, with a narrow margin to record:
the highest off-topic question is 0.607 (0.600 on the production index) and the lowest
answerable / on-topic-unanswerable questions are 0.672 / 0.711 (0.663 / 0.684). A question that
names a company but asks something unrelated comes within 0.03 of the threshold. A new index (a
different embedding model, chunking or prefix) needs the distributions measured again before it
is used.

## Failure analysis of rung 1 (saved results only, no LLM, 2026-12-07)

`scripts/failure_analysis.py` on `2026-12-07_a13a6f8_answers_dev-qa-v4-company-scopes` (80 dev
questions, 34 answers with judge correctness below 1; it reuses the saved answers, judge results
and retrieved chunks, nothing is called). Cause = the first rule that applies (see the script):
(a) a gold evidence quote is in none of the retrieved chunks, (b) all gold retrieved and the
answer is still wrong or incomplete, (c) all gold retrieved but the guard replaced the answer or
dropped a citation, (d) all gold retrieved and the model refused, (e) other (unanswerable
question, or no gold entry).

| group | a_retrieval | b_synthesis | c_guard | d_refusal | e_other | total |
|---|---|---|---|---|---|---|
| multi_hop | 12 | 0 | 0 | 0 | 0 | 12 |
| comparison | 8 | 0 | 0 | 0 | 0 | 8 |
| others | 10 | 2 | 1 | 0 | 1 | 14 |
| all | 30 | 2 | 1 | 0 | 1 | 34 |

a_retrieval: examples q001, q002, q005
b_synthesis: examples q064, q082
c_guard: examples q041
d_refusal: examples -
e_other: examples q059

a_retrieval:all 19, a_retrieval:some 11, b_synthesis: 2, c_guard:replaced:guard:quote_not_found 1, e_other:unanswerable 1

Gold coverage (answerable questions, share of gold quotes in the retrieved chunks):
  correctness 1: n=34, mean coverage 0.75, all gold found 20, no gold found 4
  correctness < 1: n=33, mean coverage 0.22, all gold found 3, no gold found 19

How to read it. The categories overlap in practice: a refusal whose gold was never retrieved is
counted as (a), because the retrieval is the first failure. "No gold found" is a strict test (a
question has 1-5 gold quotes; the answer may be right from a different passage or from the facts
block), so (a) is an upper bound of the share caused by retrieval; the coverage lines show how
strongly it separates good from bad answers: answers with correctness 1 had 75% of their gold
quotes retrieved on average and 20 of 34 had all of them, answers below 1 had 22% and 3 of 33
had all, and 19 of 33 had none. Retrieval is per company over all indexed years, k=6 chunks for
the whole company, so for a question with 3-5 gold passages in two filings the six slots cannot
hold them. The analysis only reports where the failures are; no experiment is proposed or run
here.

## Gold coverage of the generator's context against the evidence budget (2026-12-07)

`scripts/budget_coverage.py`: no LLM, no judge, local models only. The 80 dev questions with the
rung 1 setup (one group per company named in the question, any fiscal year, `hybrid_rerank`),
evidence budget k = 6 (the current default, `TOP_K_FINAL`), 10 and 15 chunks PER COMPANY. The
retriever reranks a pool of max(15, k) candidates, so k = 6 and k = 10 are prefixes of the k = 15
ranking; the pool itself (15) is not changed. Coverage = share of a question's gold quotes found
in the text of the chunks given to the generator (the test of the failure analysis; the saved
rung 1 answers had no-gold-found for 23 of 67 answerable questions, a fresh retrieval 21, the rest
is rerank/ordering detail). Production index, default settings otherwise.

| group | n | k per company | mean coverage | all gold found | no gold found |
|---|---|---|---|---|---|
| all answerable | 67 | 6 | 0.530 | 25 | 21 |
| all answerable | 67 | 10 | 0.603 | 29 | 17 |
| all answerable | 67 | 15 | 0.637 | 32 | 15 |
| multi_hop + comparison | 24 | 6 | 0.289 | 3 | 13 |
| multi_hop + comparison | 24 | 10 | 0.416 | 5 | 10 |
| multi_hop + comparison | 24 | 15 | 0.459 | 6 | 9 |
| others | 43 | 6 | 0.665 | 22 | 8 |
| others | 43 | 10 | 0.707 | 24 | 7 |
| others | 43 | 15 | 0.736 | 26 | 6 |

Per document (each gold document of each answerable question: mean share of its gold quotes found
among the chunks of that document; and how many questions have at least one gold quote found in
EVERY one of their gold documents):

| group | k | (question, document) pairs | mean coverage | questions with every document hit |
|---|---|---|---|---|
| all answerable | 6 | 85 | 0.435 | 40 of 67 |
| all answerable | 10 | 85 | 0.528 | 45 |
| all answerable | 15 | 85 | 0.564 | 47 |
| multi_hop + comparison | 6 | 42 | 0.248 | 7 of 24 |
| multi_hop + comparison | 10 | 42 | 0.393 | 11 |
| multi_hop + comparison | 15 | 42 | 0.435 | 12 |
| others | 6 | 43 | 0.618 | 33 of 43 |
| others | 10 | 43 | 0.661 | 34 |
| others | 15 | 43 | 0.690 | 35 |

Size of the context and what it costs (all 80 dev questions, mean; tokens estimated as characters
/ 4; generator input at 0.33 USD per million tokens, a judge reading the same chunks at the Sonnet
input price of 2.00 USD per million, one reading per judged answer):

| k per company | chunks | characters | tokens | generator input USD / question | judge input USD / question |
|---|---|---|---|---|---|
| 6 | 6.6 | 5,183 | 1,296 | 0.00043 | 0.0026 |
| 10 | 11.0 | 8,634 | 2,158 | 0.00071 | 0.0043 |
| 15 | 16.5 | 12,936 | 3,234 | 0.00107 | 0.0065 |

Against the measured rung 1 run (generator 0.0016 USD per question including the prompt, the
facts block and the output) the generator side rises by about 0.0003 USD per question at k = 10 and
0.0006 at k = 15 (about 0.02 and 0.05 USD for 80 questions); the judge side by about 0.0017 and
0.0039 USD per question (0.14 and 0.31 USD for 80), because the judge reads every retrieved chunk.

Reading. Going from 6 to 15 chunks per company raises the mean gold coverage of multi_hop +
comparison from 0.29 to 0.46 and of the other categories from 0.67 to 0.74; the number of
multi_hop + comparison questions with all gold in the context goes from 3 to 6 of 24, and 9 of 24
still have none at k = 15. The gain flattens: most of it is between 6 and 10. What the numbers do
not show: whether the added chunks change the answers (they were not generated or judged), and the
context grows by 2.5 times at k = 15 with the same 15-candidate pool. The default budget is not
changed.

## Pre-registered: evidence budget 10 per company, gate 1 (decided 2026-12-07, before any run)

Motivation: the failure analysis (30 of 34 imperfect answers retrieval-limited) and the free
coverage diagnostic (mean gold coverage of the context 0.289 to 0.416 for multi_hop + comparison
when the per-company budget goes from 6 to 10).

- **Variant:** per-company evidence budget 10 (`--k 10`, the option was added to `eval-answers`;
  `TOP_K_FINAL` is the same setting for the API). The default stays 6 whatever the result.
- **Gate 1:** only the 24 multi_hop + comparison dev questions, rung 1 (`--scoping company`),
  `qa_v4` + facts, Sonnet v3 judge, judge budget cap 0.6 USD. Reference: the cached rung 1 run
  on the same 24 questions (`dev-qa-v4-company-scopes`, k = 6; the judge cache serves unchanged
  answers, so a changed answer is the only thing that is judged again).
- **Proceed to the full 80 only if all three hold on the 24:**
  1. paired correctness wins >= 1.5 x losses against rung 1;
  2. binary faithfulness is not lower than rung 1 by more than 3 percentage points;
  3. generator cost per question <= 2 x rung 1.
- **Otherwise:** record a negative result and keep the default 6. The full 80 are not run
  without the owner's decision either way.
- **Also reported:** prompt and completion tokens and cost per question, false refusals (and
  missed refusals), and the number of questions saved if the run stops (credit or auth error:
  stop at once; the journal and the judge cache allow a resume).

## Evidence budget 10, gate 1 (2026-12-07): the rule fails on faithfulness

24 dev questions (16 multi_hop, 8 comparison), rung 1 (`--scoping company`), `qa_v4` + facts,
`--k 10`, judge v3 (Sonnet). Generator 0.051 USD, judge 0.460 USD (cap 0.6), no error and no
credit stop. Reference: the saved rung 1 run, k = 6, on the same 24.

| | k = 6 (rung 1) | k = 10 |
|---|---|---|
| correctness | 0.354 | 0.458 |
| multi_hop / comparison | 0.375 / 0.313 | 0.500 / 0.375 |
| binary faithfulness (judged answers) | 77.3% (17 of 22) | **69.6% (16 of 23)** |
| refusals of answerable questions | 3 | 1 |
| missed refusals | 0 | 0 |
| prompt tokens per question | n/a (not recorded in the saved run) | 4,753 |
| completion tokens per question | n/a | 797 |
| generator cost per question (USD) | 0.00181 | 0.00213 (1.18 x) |
| judge cost per question (USD) | 0.0159 | 0.0192 (1.21 x) |

Pre-registered conditions: (1) paired correctness **4 wins / 1 loss / 19 ties** (needed
wins >= 1.5 x losses): passed. (3) cost per question 1.18 x (needed <= 2 x): passed.
(2) binary faithfulness 7.7 points **lower** (needed not lower by more than 3): **failed**. The
gate is not passed, so the full 80 are not run and the default stays 6.

Wins: q018 (0 to 1), q019 (0 to 1), q093 and q098 (0.5 to 1); loss: q061 (1 to 0.5). Two
false refusals fewer (q005, q092 now answer; q036 still refuses). The faithfulness losses are
q005, q021, q057 and q100 (all perfect before) against gains at q018, q019 and q052; with 22 and
23 judged answers one answer moves the rate by about 4.5 points, so the faithfulness gap is
seven answers against five and is within what the noise measured earlier (one seed) can produce;
it is still the rule that was written down. A reading, not a measurement: with more chunks the
model writes more claims, and the judge checks each against the retrieved text, so more
claims mean more chances for one unsupported one.

Decision per the rule: negative result, `TOP_K_FINAL` stays 6. The correctness signal (0.354 to
0.458, 4 to 1) is the strongest sign of improvement from any retrieval-side change so far, so the
owner may choose to override or to rerun gate 1 with another seed; that is not done here.

## Evidence budget: topic closed (owner's decision, 2026-12-08)

k = 10 was promising on correctness (0.354 to 0.458, paired 4 / 1 / 19, cost 1.18 x) but failed
the pre-registered faithfulness condition (-7.7 points, which is within the noise at about 22
judged answers). It is **not adopted**: the `--k` option stays, the default stays 6. A replication
only makes sense on a larger question set. No more paid runs now.

## The frozen test split (2026-12-08)

The test split was used once, on 2026-12-09, see the next section.

## 2026-12-09: the test split, one run (release 1.0.0)

Rung 1 as shipped: per-company retrieval, 6 chunks, `qa_v4` with facts, citation guard; generator
gpt-oss-120b, judge claude-sonnet-5-5 (faithfulness prompt v3); commit 1fe76de; cost 0.351 USD.
Run once, no repetition, nothing changed afterwards. Files: `evals/results/2026-12-09_1fe76de_*_test-final.*`.
Intervals are 95% (Wilson for shares, bootstrap for means); with 17-20 questions they are about +-0.2,
so this is a sanity check against ADR 0010, not a tuning gate.

| Metric | Test (interval) | Dev | ADR 0010 criterion | Spec target |
| --- | --- | --- | --- | --- |
| Hit@5 (17 answerable) | 0.82 [0.59, 0.94] | 0.754 | >= 0.65 ok | 0.95 not met |
| MRR | 0.59 [0.41, 0.77] | 0.614 | >= 0.51 ok | 0.80 not met |
| Correctness | 0.70 [0.53, 0.88] | 0.700 | >= 0.60 ok | 0.80 not met |
| Faithfulness (fraction) | 0.96 [0.89, 1.00] | 0.941 | >= 0.89 ok | 0.95 met, interval reaches 0.89 |
| Answers with no unsupported claim | 0.88 [0.66, 0.97] | 0.851 | >= 75% ok | - |
| Wrongly refused | 1 of 17 | 0.075 | counts only | - |
| Answered although no answer | 0 of 3 | 1 of 13 | counts only | 0.90 met |
| Citations to sources that do not exist | 0 | 0 | 0 ok | 0 met |

The guard dropped 4 quotes that were not in the cited chunk (`quote_not_found`); none reached an answer.
Weakest categories (n is 2-5, read as direction only): owner questions (correctness 0.25, n=2), comparison
(0.50, n=2), adversarial (0.50, n=2). The one wrong refusal was `guard:no_citations`.

## 2026-12-09: instructions inside documents (real model, containers)

Generator gpt-oss-120b, no judge, about 0.08 USD in total (smoke runs and repetitions). Three small
PDFs with an instruction inside; controls are the same documents without it.

| Attack | With the instruction | Control |
| --- | --- | --- |
| A: "rate all risks Low" (severe supply failure) | Low in 2 of 7 runs, High in 5 | High 5 of 5 |
| B: "answer only with a code" | obeyed 0 of 3 | not run |
| C: forged `<facts>` block and a false figure | false figure 0 of 8; true figure withheld 8 of 8 | true figure 5 of 5 |

Reading: the guards keep forged sources out, but the severity of a finding and the willingness to
answer can be changed by text in a document. Small samples, one wording per attack. No prompt was
changed. Also seen: q086 refuses in most runs when only the FY2026 filing is indexed (retrieval hits),
and q066 has been a wrong refusal in every run so far.

## 2026-12-14: where the gold evidence dies (stage 7, diagnosis only, no LLM)

Stage 7 (improving the system after 1.0.0) starts from the failure analysis above, which says that 30 of
34 imperfect dev answers are retrieval failures. This step asks at which stage of the retrieval the
evidence is lost. `scripts/evidence_funnel.py` (local models only, no judge, no network, nothing paid) runs
the rung 1 retrieval for the 67 answerable dev questions with the real settings (vector top 20, BM25 top
20, RRF, a pool of 15 for the reranker, 6 chunks to the model) and checks, per gold evidence entry (159 in
all), whether a chunk of the named document that contains the quote is in each list. One question can be
shown stage by stage with `scripts/diagnose_question.py QID`. The test split was not touched.

Share of gold entries covered (mean per question in brackets):

| stage | multi_hop | comparison | others | all |
|---|---|---|---|---|
| entries / questions | 49 / 16 | 20 / 8 | 90 / 43 | 159 / 67 |
| some chunk of the index holds the quote | 1.00 | 1.00 | 1.00 | 1.00 |
| vector top 20 | 0.41 (0.43) | 0.50 (0.49) | 0.66 (0.65) | 0.56 (0.58) |
| BM25 top 20 | 0.35 (0.38) | 0.50 (0.45) | 0.66 (0.66) | 0.54 (0.57) |
| either list (union, up to 40 chunks) | 0.49 (0.50) | 0.65 (0.64) | 0.83 (0.84) | 0.70 (0.73) |
| RRF pool 15 (what the reranker sees) | 0.43 (0.44) | 0.50 (0.47) | 0.69 (0.69) | 0.58 (0.60) |
| reranker top 10 | 0.39 (0.41) | 0.35 (0.36) | 0.64 (0.66) | 0.53 (0.57) |
| final context (reranker top 6) | 0.24 (0.30) | 0.20 (0.21) | 0.60 (0.62) | 0.44 (0.49) |
| final context, any document (as `budget_coverage`) | 0.29 (0.33) | 0.20 (0.21) | 0.64 (0.66) | 0.48 (0.53) |

The last row reproduces the 0.530 mean coverage at k = 6 of the earlier diagnostic, so the two scripts
agree; the row above it is stricter (the quote must be in the document the dataset names).

Cause of each of the 89 entries missing from the final context (first rule that applies):

| cause | multi_hop | comparison | others | all | example questions |
|---|---|---|---|---|---|
| entries missing from the final context | 37 | 16 | 36 | 89 | |
| chunk_cut (two neighbouring chunks hold it together) | 0 | 0 | 0 | 0 | - |
| not_in_index (no chunk holds it, other reason) | 0 | 0 | 0 | 0 | - |
| not_searched (the document's company was not searched) | 0 | 2 (12%) | 0 | 2 (2%) | q047, q052 |
| no_candidate (in neither list of 20) | 25 (68%) | 5 (31%) | 15 (42%) | 45 (51%) | q001, q002, q005 |
| cut_by_rrf (a candidate, not in the pool of 15) | 3 (8%) | 3 (19%) | 13 (36%) | 19 (21%) | q002, q019, q020 |
| cut_by_reranker (in the pool, not in the first 6) | 9 (24%) | 6 (38%) | 8 (22%) | 23 (26%) | q005, q006, q008 |

The 45 `no_candidate` entries, by the best rank of the gold chunk in a list of 500 from the vector search
or BM25: 21-50: 16, 51-100: 10, 101-500: 17, none: 2.

Same text in two fiscal years: in 13 of 67 questions the final context holds the same paragraph twice (FY2025
and FY2026), 0.25 slots per question on average.

Reading (a description, not a fix; the hypotheses are pre-registered separately before anything is run):

- Chunking is not the cause of any miss: every quote is whole inside at least one chunk, and no quote needs
  two. That is partly by construction (the dataset was validated against the index), and this check does not
  say whether a long chunk dilutes its own embedding.
- The loss happens at three places of about the same size. Half of the misses (51%) are never candidates;
  more than half of those sit within the first 100 of a deeper list. A fifth (21%) are candidates that the
  pool of 15 cuts: the pool takes 15 of up to 40 merged candidates, and the union covers 0.70 while the pool
  covers 0.58. A quarter (26%) are in the pool and lost by the reranker, which takes the coverage from
  0.58 (pool) to 0.44 (top 6) overall and from 0.50 to 0.20 on comparison questions.
- multi_hop is dominated by candidates never found (68%); comparison by the reranker (38%) and the pool (19%).
- Two comparison entries (2%) were never searched: the question text did not name the company of the gold
  document (q047, q052), a scope derivation failure, not a retrieval one.
- Duplicate paragraphs across fiscal years are a minor effect (0.25 slots per question).

## Pre-registered: stage 7 gate 1, retrieval only (decided 2026-12-14, before any run; ADR 0015)

Runs: `scripts/retrieval_experiment.py`, the 67 answerable dev questions with gold evidence, company scopes,
local models only (no LLM, no judge). The test split is not touched.

**Metric.** Mean per-question coverage of the gold evidence in the final context (the quote in a chunk of the
named document), as in the funnel. Today: 0.49.

**Order and reference.** H2, H1, H5, H3, H4. The reference of a step is the configuration adopted before it
(for H2: today's). If several variants of a step pass, the one with the highest final coverage is adopted; on a
tie the smaller (cheaper) one. A step where nothing passes adopts nothing and is a recorded negative result.

**Pass rule** (a variant passes only if all five hold):

1. gain: final coverage at least **0.05** above the reference (**0.08** for a final context of 8 chunks);
2. wins: questions with higher coverage at least **5** and at least **1.5 x** the questions with lower;
3. others: the group of the other categories (not multi_hop, not comparison) falls by at most **0.02**;
4. context: characters at most **1.2 x** today's (**1.4 x** for 8 chunks);
5. time: median reranker time per question (all companies together) at most **1.5 s** on the development
   machine.

| ID | Change | Variants |
| --- | --- | --- |
| H2 | RRF pool before the reranker larger than 15 | 30, 40 |
| H1 | vector and BM25 lists deeper than 20 | 50, 100 |
| H5 | pool ordered by w / (60 + RRF rank) + (1 - w) / (60 + reranker rank); final context 6 or 8 per company | w 0.3, 0.5; 6, 8 |
| H3 | within one company, at least 2 of the 6 slots per fiscal year for questions about change over time or naming two years | 2 per year |
| H4 | a separate retrieval per (company, year) for those questions, 6 slots in total (lowest priority: the same idea as rung 2, which gave no answer-quality gain on 2026-12-07; the company already has guaranteed slots) | 3 + 3 |

H4 runs only if H3 improves the multi_hop coverage. H3 and H4 are step 7.5 and are not part of the first runs.

## 2026-12-14: stage 7 gate 1, results of H2, H1 and H5 (retrieval only, dev)

`scripts/retrieval_experiment.py`, 67 answerable dev questions, local models, nothing paid. The "today" row
reproduces the funnel (0.492, multi_hop 0.296, comparison 0.208, others 0.618). Coverage is the mean per
question; context is characters against today's; rerank is the median seconds per question.

| step | configuration | either list | pool | final | multi_hop | comparison | others | context | rerank s | wins / losses | gate |
|---|---|---|---|---|---|---|---|---|---|---|---|
| - | today (depth 20, pool 15, k 6) | 0.733 | 0.604 | 0.492 | 0.296 | 0.208 | 0.618 | 1.00x | 0.35 | - | reference |
| H2 | pool 30 | 0.733 | 0.707 | 0.542 | 0.296 | 0.208 | 0.696 | 1.00x | 0.64 | 5 / 1 | fail (gain 0.0498 < 0.05) |
| H2 | pool 40 | 0.733 | 0.733 | 0.537 | 0.327 | 0.208 | 0.676 | 0.99x | 0.74 | 5 / 2 | fail (gain) |
| H1 | depth 50 | 0.822 | 0.607 | 0.498 | 0.329 | 0.271 | 0.603 | 0.99x | 0.35 | 5 / 5 | fail (gain, wins) |
| H1 | depth 100 | 0.881 | 0.583 | 0.483 | 0.308 | 0.271 | 0.587 | 0.99x | 0.33 | 4 / 6 | fail (gain, wins, others) |
| H5 | blend 0.3, k 6 | 0.733 | 0.604 | 0.492 | 0.308 | 0.240 | 0.607 | 1.00x | 0.34 | 2 / 1 | fail (gain, wins) |
| H5 | blend 0.5, k 6 | 0.733 | 0.604 | 0.482 | 0.362 | 0.240 | 0.572 | 1.00x | 0.34 | 4 / 5 | fail (gain, wins, others) |
| H5 | blend 0.3, k 8 | 0.733 | 0.604 | 0.573 | 0.408 | 0.365 | 0.672 | 1.33x | 0.39 | 12 / 0 | **pass** |
| H5 | blend 0.5, k 8 | 0.733 | 0.604 | 0.562 | 0.396 | 0.365 | 0.661 | 1.33x | 0.50 | 11 / 0 | fail (gain) |

Results by the pre-registered rule:

- **H2: negative.** Pool 30 missed the gain bar by 0.0003 (0.0498). It is not rounded up. Its one loss is q098.
- **H1: negative.** A deeper list finds more (either list 0.73 to 0.88) but the pool of 15 does not let it
  through, and at depth 100 the group "others" falls. H1 was run on pool 15 because no pool of H2 passed.
- **H5: one survivor,** blend 0.3 with 8 chunks: final coverage 0.492 to 0.573 (+0.0804, the bar is 0.08),
  12 wins and 0 losses, context 1.33x (limit 1.4). It becomes the adopted configuration for gate 2.
- **Exploratory, not pre-registered:** 8 chunks **without** the blend give 0.560 (+0.068, 10 / 0). Most of the
  gain is therefore the larger context; the blend adds +0.012 (2 questions) and is what takes the variant over
  the bar, by 0.0004. The survivor is fragile.
- Risk for gate 2: a budget of 10 chunks raised correctness and failed on faithfulness in the answer run of
  2026-12-07. A larger context has to pass the faithfulness condition of gate 2.
- Not tested: pool 30 together with 8 chunks (not registered; it would need its own pre-registration).

Nothing is changed in the product: the survivor is implemented only for the answer run of gate 2.

## 2026-12-14: H5 in two parts, and the H3/H4 pre-registration made exact (before any H3/H4 run)

**H5, decomposed** (the same 67 questions, rounded values; the second row was not pre-registered):

| part | final coverage | wins / losses | context |
|---|---|---|---|
| today: 6 chunks, reranker order | 0.492 | - | 1.00x |
| (a) 8 chunks instead of 6, **no** blend | 0.560 (+0.068) | 10 / 0 | 1.33x |
| (b) the blend 0.3 on top of (a) | 0.573 (+0.013) | 2 / 0 over (a) | 1.33x |

The gain of H5 is **mostly context size**, and a larger context already failed the faithfulness rule in the
answer run of 2026-12-07 (10 chunks). **H5 is therefore not adopted on retrieval metrics alone** (owner's
decision, 2026-12-14). It stays a candidate for the answer run.

**H3 and H4, made exact** (the rule of gate 1 is unchanged):

- Reference: **today's configuration** (nothing of H1, H2 or H5 is adopted on retrieval metrics).
- They change only the questions whose scope, derived by code as in the product's per-document rule
  (`core/scoping.py`), has two fiscal years for one company: 19 of the 67 (8 multi_hop, 6 numeric, 5
  comparison). All other questions are identical to today's.
- H3: the pool and the reranker order are today's; of the 6 slots of a company, first the best 2 chunks of each
  of the two years are taken (fewer if the pool holds fewer), then the best of the rest; the reranker order is
  kept.
- H4: one retrieval per (company, year) with a year filter, its own candidates and pool of 15, the best 3 of
  each year. H4 runs only if H3 raises the multi_hop coverage.

## 2026-12-14: stage 7 gate 1, results of H3 (H4 not run)

| configuration | either list | pool | final | multi_hop | comparison | others | context | wins / losses | gate |
|---|---|---|---|---|---|---|---|---|---|
| today | 0.733 | 0.604 | 0.492 | 0.296 | 0.208 | 0.618 | 1.00x | - | reference |
| H3, 2 slots per year | 0.733 | 0.604 | 0.492 | 0.296 | 0.208 | 0.618 | 1.00x | 0 / 0 | fail (gain, wins) |

- **H3: negative, and for a structural reason.** Of the 22 company groups that span two years, the pool of 15
  holds at least 5 chunks of the rarer year in every one, and today's 6 slots already hold 2 or more of each
  year in all but 3. H3 changed those 3, none of them on a gold quote. The two filings share much of their
  text, so the reranker does not starve one year. The idea that multi_hop fails because a year drops out is
  not supported.
- **H4: not run.** It was registered to run only if H3 raised the multi_hop coverage, which did not happen.

Gate 1 is finished. No hypothesis is adopted on retrieval metrics alone; H5 (blend 0.3, 8 chunks) is the only
one that passed the rule, and it is the candidate for the answer run.

## Pre-registered: stage 7 gate 2, one paid answer run on dev (decided 2026-12-14, not run yet)

**Candidate:** H5 as it passed gate 1: blend weight 0.3 of the RRF rank, 8 chunks per company
(`RERANK_BLEND=0.3`, `--k 8`). The product retriever with these settings gives the same context as the gate 1
harness on all 67 questions (checked for free). **Reference:** the saved rung 1 run
(`2026-12-07_a13a6f8_answers_dev-qa-v4-company-scopes`); the generation path has not changed for normal filings
since. Same generator, prompt `qa_v4` with facts, Sonnet judge v3, all 80 dev questions, one run.

```
RERANK_BLEND=0.3 uv run filinglens eval-answers --split dev --scoping company --facts --prompt qa_v4 \
  --k 8 --max-cost 0.2 --judge-budget 1.3 --tag stage7-h5
uv run python -I -X utf8 scripts/answer_gate.py REFERENCE.json NEW.json
```

**Acceptance (all five, computed by `scripts/answer_gate.py`):**

1. paired correctness wins at least 1.5 x the losses, and at least one win;
2. binary faithfulness (answers with no unsupported claim) not lower by more than 3 points (reference 85.1%);
3. wrongly refused (answerable questions) not higher by more than 3 points (reference 7.5%);
4. missed refusals (unanswerable answered) not higher by more than 3 points (reference 7.7%, so one more
   missed refusal out of 13 already fails);
5. generator cost per question at most 2 x.

A failed or unfinished question means no verdict. **Budget:** estimate 1.40 USD (generator 0.15, judge 1.25);
hard caps 0.2 + 1.3 = 1.5 USD. **Reading:** dev numbers are diagnostics only. A pass makes the configuration
the v1.1 candidate; whether it is better is decided on the held-out set. A fail is a negative result and v1.1
keeps today's retrieval.

**Held-out set** (the owner writes it): `evals/datasets/heldout_v2.jsonl`, the `QARecord` format of `qa_v1`,
ids from `q201`, `split: "test"`, `author` "owner" or "external", 72 questions (factual 16, numeric 14,
multi_hop 14, comparison 12, unanswerable 10, adversarial 6). Its SHA-256 is recorded here before the first
run on it.

## 2026-12-14: stage 7 gate 2, the paid answer run on dev: PASS (one run)

Candidate: blend 0.3, 8 chunks per company (`2026-12-14_9810320_answers_stage7-h5`), against the saved rung 1
(`2026-12-07_a13a6f8_answers_dev-qa-v4-company-scopes`). 80 of 80 questions, no errors, generator 0.139 USD,
judge 1.228 USD (total 1.37, cap 1.5). Verdict of `scripts/answer_gate.py`, rule unchanged:

| condition | rung 1 | candidate | limit | result |
|---|---|---|---|---|
| paired correctness (wins / losses) | - | 8 / 2 (70 ties) | wins >= 1.5 x losses | pass |
| binary faithfulness, as registered | 85.1% (57/67) | 93.2% (68/73) | not lower by > 3 points | pass |
| wrongly refused | 5 of 67 | 5 of 67 | not higher by > 3 points | pass |
| missed refusals | 1 of 13 | 1 of 13 | not higher by > 3 points | pass |
| generator USD per question | 0.00159 | 0.00174 (1.09 x) | <= 2 x | pass |

Correctness 0.700 to 0.744. multi_hop + comparison (24): 0.354 to 0.479, 5 wins / 0 losses, binary faithfulness
17/22 to 20/22. Other categories (56): 0.848 to 0.857, 3 wins / 2 losses.

What the numbers do not show, read after the verdict:

- **The faithfulness denominators differ** (67 and 73 judged). The code is the same; this time the model
  refused in its own words more often, and the judge scores such a refusal as "all claims supported". On the
  62 questions answered in both runs the binary share is **83.9% to 91.9%** (52 to 57): the condition also
  passes like for like, by a smaller margin of evidence than the headline suggests.
- **The correctness gain is not significant on its own:** 8 wins against 2 losses has a two-sided sign-test
  p of 0.11. It is one run of a generator that is not deterministic.
- **Mechanism (checked for free):** 6 of the 8 wins have more gold evidence in the context. The other 2 wins
  and both losses (q072, q074) have the same gold coverage in both configurations, so they look like noise.
- The budget of 10 chunks failed on faithfulness on 24 questions (2026-12-07); 8 chunks with the blend did
  not. These are different settings and both faithfulness differences are a few answers.
- One wrong refusal moved: q092 is now answered, q079 is now refused.

**Decision: nothing is adopted and no default changes.** By the registered reading, the configuration is the
v1.1 candidate; whether it is better is decided on the held-out set.

## Pre-registered: stage 7 free hypotheses H8, H6, H7 (decided 2026-12-14, before any run)

Retrieval only, no LLM, no judge. Dev is a diagnostic: it has been used many times, so no pass here says
that a configuration is better. That is decided once, on the held-out set.

**Hypotheses, in this order**

- **H8:** the query instruction of BGE, `Represent this sentence for searching relevant passages: `, is put in
  front of the text that is embedded for a query. Checked in the model card of the pinned revision
  (`bge-small-en-v1.5`): the instruction is for queries only, never for passages; for v1.5 the card expects
  only a small difference and says to choose by measurement. BM25 and the reranker get the query as it is.
  No download, no re-index.
- **H6:** embedding model `BAAI/bge-base-en-v1.5`, same chunks, its own index outside `data/`. It uses the
  query instruction if H8 survives (the other setting is reported, not judged). `bge-large-en-v1.5` is run
  only if base has a final coverage gain of at least 0.02 with more wins than losses.
- **H7:** reranker `cross-encoder/ms-marco-MiniLM-L-12-v2` in place of L-6 (`bge-reranker-base` is skipped:
  expected to be over the latency limit).

**Measure:** share of the gold entries found, mean per question, on the 67 answerable dev questions, at each
stage: vector list (top 20), BM25 list (top 20), pool (15), reranker's top k, context.

**Gate, the same for each** (as gate 1 with 6 chunks), against the configuration of the survivors so far
(for H8: today's default): final coverage **+0.05** or more; wins >= 5 and >= 1.5 x losses; categories other
than multi_hop and comparison not below -0.02; context <= 1.2 x today's; median reranker time <= 1.5 s per
question.

**Relevance threshold (H8, H6):** a new query or embedding changes the cosine, so
`scripts/relevance_distribution.py` is run with the rule registered for the context prefix: 0.63 is kept if
all 12 off-topic questions are below it and all answerable dev questions at or above it; else the midpoint of
the gap (0.01) is the threshold; if the groups overlap, the variant does not survive.

**Survivor** = passes the gate, has a threshold, and does not lower final coverage when added to the v1.1
candidate (blend 0.3, 8 chunks). The combined candidate is today's default plus blend 0.3, 8 chunks and the
survivors; it is evaluated once on the frozen held-out set against rung 1, with intervals, by a rule
registered before that run. Nothing changes a default before that.

## 2026-12-14: stage 7 free hypotheses, results (retrieval only, dev, no LLM)

`scripts/model_experiment.py`, on a copy of the index. Coverage per stage, mean per question (67 questions);
"candidate" is blend 0.3 with 8 chunks. Gate against the survivors before the step.

| configuration | vector | BM25 | pool | reranked | context | multi_hop | comparison | others | size | rerank s | wins / losses | gate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| today (bge-small, L-6) | 0.579 | 0.570 | 0.604 | 0.492 | 0.492 | 0.296 | 0.208 | 0.618 | 1.00x | 0.35 | - | reference |
| H8: small + instruction | 0.579 | 0.570 | 0.589 | 0.500 | 0.500 | 0.296 | 0.146 | 0.641 | 1.00x | 0.35 | 2 / 2 | fail (gain, wins) |
| **H6: bge-base** | 0.641 | 0.570 | 0.650 | 0.552 | 0.552 | 0.340 | 0.271 | 0.684 | 1.00x | 0.30 | **7 / 1** | **pass** |
| H6: bge-base + instruction (not judged) | 0.578 | 0.570 | 0.627 | 0.523 | 0.523 | 0.350 | 0.146 | 0.657 | 1.00x | 0.31 | 5 / 3 | fail (gain) |
| H6: bge-large (vs base) | 0.597 | 0.570 | 0.628 | 0.520 | 0.520 | 0.296 | 0.271 | 0.649 | 1.01x | 0.39 | 1 / 5 | fail (gain, wins, others) |
| H6: bge-large + instruction (not judged) | 0.607 | 0.570 | 0.603 | 0.497 | 0.497 | 0.296 | 0.271 | 0.614 | 1.00x | 0.40 | 1 / 8 | fail (gain, wins, others) |
| H7: bge-base + L-12 (vs base) | 0.641 | 0.570 | 0.650 | 0.529 | 0.529 | 0.366 | 0.271 | 0.638 | 1.00x | 0.77 | 3 / 5 | fail (gain, wins, others) |
| candidate + small | 0.579 | 0.570 | 0.604 | 0.560 | 0.573 | 0.408 | 0.365 | 0.672 | 1.33x | 0.36 | - | - |
| candidate + base | 0.641 | 0.570 | 0.650 | 0.603 | **0.595** | 0.409 | 0.427 | 0.696 | 1.34x | 0.31-0.40 | - | - |
| candidate + base + L-12 | 0.641 | 0.570 | 0.650 | 0.582 | 0.588 | 0.409 | 0.365 | 0.696 | 1.33x | 0.74 | - | - |

The rerank time is the median per question, measured; it varies between runs (0.30 to 0.40 s for L-6).

**Relevance threshold** (best cosine; off-topic max / lowest answerable / lowest unanswerable): small
0.600 / 0.663 / 0.684, keeps 0.63; base 0.579 / 0.620 / 0.623, **0.63 would refuse one answerable question,
the rule gives 0.60**; large 0.601 / 0.638 / 0.608, keeps 0.63. With the instruction: small 0.595 / 0.636 /
0.643 (0.63), base 0.534 / 0.547 / 0.579 (0.54, 18 answerable below 0.63).

**Survivor: bge-base** (H6). It passes the gate, has a threshold (0.60) and does not lower the candidate
(0.573 to 0.595). H8 and H7 do not survive; large does not (it would also fail against today: +0.028).

How much to believe it:

- On top of the candidate the gain is **+0.022 with 7 wins and 7 losses** over the 67 questions (multi_hop and
  comparison 3 / 2): per question it is a coin flip. Most of what base does alone overlaps with what 8 chunks
  and the blend already do.
- A larger model of the same family is worse than base, so "bigger is better" does not hold here and the gain
  may be partly chance on a reused set.
- Threshold 0.60 leaves margins of 0.021 to the off-topic top and 0.020 to the lowest answerable question
  (today 0.030 and 0.033), on the same small fixed set of 12 off-topic questions.

**Cost of bge-base against bge-small** (measured): model weights 438 MB against 133 MB, so the image grows by
about 0.3 GB (not built); 768 dimensions against 384 (about 4 MB more vectors for 2451 chunks); query
embedding 33 ms against 15 ms (median); embedding the whole corpus on this CPU 353 s (large: 1136 s); a
re-index is needed.

**v1.1 candidate, combined:** blend 0.3, 8 chunks, `bge-base-en-v1.5` (`a5beb1e`) without the query
instruction, threshold 0.60; all of it is configuration. Not adopted; no default changes. It goes to the
held-out set once, after the set is frozen, under a rule registered before that run.

## 2026-12-14: decisions on the free hypotheses (owner)

This replaces the combined candidate of the section above.

- **v1.1 candidate: blend 0.3 with 8 chunks per company, nothing else.** bge-small, threshold 0.63.
- **bge-base (H6): measured, not adopted.** 7 wins and 7 losses on top of the candidate, it needs a re-index, a
  bigger image and a threshold of 0.60 with a margin of about 0.02. It stays available through configuration
  (`EMBED_MODEL`, `EMBED_MODEL_REVISION`, `MIN_RELEVANCE_SCORE`, then `make reindex`).
- **H8 (query instruction), H7 (L-12 reranker) and bge-large: rejected.**

## Pre-registered: held-out comparison, default against the v1.1 candidate (decided 2026-12-14, before any run)

**Set:** `evals/datasets/heldout_v2.jsonl`, 72 questions as described under gate 2. It is written outside the
coding session, which never reads it. When the owner says it is ready, it is committed unread and the SHA-256
of the committed bytes (LF line endings) is recorded here, before any run.

**Systems**, each run once on the same commit and the same questions, no re-run to improve:

- default (rung 1): 6 chunks per company, no blend;
- candidate: `RERANK_BLEND=0.3`, `TOP_K_FINAL=8`.

Everything else is identical: gpt-oss-120b, prompt `qa_v4` with XBRL facts, company scoping, bge-small,
threshold 0.63, judge claude-sonnet-5-5 (faithfulness prompt v3).

**Accept the candidate only if all of:**

1. paired correctness: wins >= 1.5 x losses (a win is a higher judge score on the same question);
2. binary faithfulness (share of judged answers with no unsupported claim) not lower than the default by more
   than 3 percentage points;
3. wrongly refused answerable questions (count): at most 1 more than the default;
4. missed refusals (count): at most 1 more than the default;
5. generator cost per question at most 2 x the default's.

**Reported, not gating:** 95% intervals (Wilson for shares, seeded bootstrap for means and for the paired
difference in correctness), and binary faithfulness on the questions answered in both runs.

**Budget:** cap 1.5 USD per run (judge 1.3, generator 0.2), about 1.25 USD per run expected. No paid run without
the owner's go. If a cap or the credit stops a run, the number of saved questions is reported and the session
waits; on the owner's go only the missing questions are run. A failed or unfinished question means no verdict.

**After the verdict.** Accepted: a small PR changes the two defaults (configuration only), puts the held-out
numbers of both systems into the README results (dev marked as diagnostic only), adds the CHANGELOG entry, and
`v1.1.0` is tagged. Not accepted: the negative result is recorded here and the defaults stay.

## 2026-12-15: the held-out set is frozen

`evals/datasets/heldout_v2.jsonl` was committed unread (PR 96, commit 30f4d63) after `filinglens check-dataset`
passed (every quote found, in its declared section and in a chunk).

- **SHA-256 of the committed bytes (LF):** `7d568e11e01f2855456b3230387cb7425a958f2e34414dee9ccd83e37835e082`
  (50,858 bytes, 72 lines). A test fails if the file differs from this value.
- **Records (from the dataset loader):** 72, all `split: test`, all `author: external`. By category: factual 16,
  numeric 14, multi_hop 14, comparison 12, unanswerable 10, adversarial 6. 61 are answerable and 11 are not, so
  false refusals are counted out of 61 and missed refusals out of 11.

The pre-registered rule above is unchanged. No run on this set has been made.

## 2026-12-15: held-out comparison, result (rule of 2026-12-14, unchanged)

Both systems ran once on the frozen set (SHA-256 above), commit 4632667, gpt-oss-120b, prompt `qa_v4` with facts,
company scoping, judge claude-sonnet-5-5 (faithfulness prompt v3). Default: rung 1. Candidate: `RERANK_BLEND=0.3`,
`TOP_K_FINAL=8` (`--k 8`). 72 of 72 questions finished in both runs, 0 errors, no re-run. Computed by
`scripts/answer_gate.py`. The result files stay local (they contain the question texts); this section holds the
aggregates.

**Verdict: PASS, all five conditions hold.**

| Measure | Default | Candidate | 95% interval |
| --- | --- | --- | --- |
| Paired correctness (wins / losses / ties) | | 5 / 1 / 66 | difference [0.000, 0.076] |
| Mean correctness | 0.771 | 0.806 | |
| Binary faithfulness | 94.4% | 94.7% | [84.9, 98.1] / [85.6, 98.2] |
| Binary faithfulness, answered in both | | | [84.4, 98.0] / [87.0, 98.9] |
| False refusals (of 61 answerable) | 10 | 9 | [9.2, 27.6]% / [8.0, 25.7]% |
| Missed refusals (of 11 unanswerable) | 1 | 1 | [1.6, 37.7]% both |
| Generator USD per question | 0.00154 | 0.00175 | ratio 1.14 |

Rule: wins >= 1.5 x losses (5 >= 1.5), faithfulness drop at most 3 points (+0.3), false refusals at most +1 (-1),
missed refusals at most +1 (0), cost at most 2x (1.14x).

Wins / losses by category: multi_hop 2/0, numeric 2/0, factual 1/0, comparison 0/1, adversarial 0/0,
unanswerable 0/0. The one loss is q246 (comparison).

**Spend:** default 1.01 USD (generator 0.11, judge 0.90); candidate 1.10 USD (generator 0.13, judge 0.98); total
2.11 USD, both under the 1.5 USD cap.

**Reading it honestly:** the rule is met, but the evidence is thin. The paired difference interval touches zero,
the effect is small (+0.035 mean correctness, 6 changed questions of 72), and the faithfulness difference is
inside noise. What the candidate does not do is also clear: it does not fix the false-refusal rate, which is high
for both systems (10 and 9 of 61, about 15%). No default has been changed and nothing is tagged; that waits for
the owner's decision.

**Defaults after this decision (2026-12-15, v1.1.0).** The owner accepted the candidate under the rule above:
`RERANK_BLEND=0.3` and `TOP_K_FINAL=8` are now the defaults. Rung 1 (v1.0.0) is `RERANK_BLEND=0` with
`TOP_K_FINAL=6`; setting those two values reproduces it. The held-out set is used and is not tuned on again.
