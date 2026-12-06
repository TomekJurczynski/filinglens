# Evaluation datasets

## `qa_draft.jsonl`

Draft of the evaluation set: 30 questions with reference answers and `gold_evidence`, written before the parser exists (increment 0.3). It becomes the starting point for `qa_v1` in stage 3. Record format: `docs/01-technical-spec.md`, section 9.1.

| Category | Count |
| --- | --- |
| factual | 8 |
| numeric | 6 |
| multi_hop (incl. `yoy`) | 6 |
| comparison | 3 |
| unanswerable | 4 |
| adversarial | 3 |

The `author` field says who wrote a record: `owner` (5 records) or `external` (25 records, prepared by a business-expert reviewer). Questions and reference answers are kept as delivered.

### Quote check (0.3)

All 65 `gold_evidence` quotes were checked against `data/raw/*.html` (tags and `ix:header` removed, whitespace normalized). Every quote is found and none is longer than 120 characters. Inline elements must be joined without a space (`$<ix:nonFraction>100</ix:nonFraction>` is `$100`), otherwise 6 quotes do not match.

### Table-row quotes

6 quotes are table rows written with `|` between cells (for example `Operating income | 29,825 | 29,348 | 27,012 |`): `q002`, `q003` (2), `q021`, `q023`, `q028`. The HTML parser (increment 2.1) writes tables in exactly this format, so the quotes match its output without changes. See "Format tabel" in `docs/edgar-notes.md`.

### `gold_chunk_ids`

`gold_chunk_ids` are not stored in the dataset. For a given index they are computed as **all** chunks of the document whose normalized text contains the quote, **regardless of section**. `section` in `gold_evidence` is only a hint for the person labeling (and `filinglens check-dataset` verifies that the quote is in the declared section). The same sentence can appear in several Items (for example in Item 1 and in Item 8), and each of those chunks is equally good evidence. A quote can also lie in the overlap of two neighbouring chunks, so there may be several chunks even within one section. A retrieval hit means that **any** of them is retrieved; Recall@k counts an evidence entry as found once at least one of its chunks is in the top k. The chunker guarantees that every quote of up to 120 characters from one section is whole inside at least one chunk (checked for 600, 900 and 1200 characters in `tests/integration/test_gold_evidence_local.py`).

## `qa_v1.jsonl` (frozen)

The evaluation set of 100 questions: `qa_draft.jsonl` (q001-q030) plus `qa_batch2.jsonl` (q031-q100, all `author: external`), merged by `scripts/build_qa_v1.py`. Category counts are 25 factual, 20 numeric, 20 multi_hop (including `yoy`), 10 comparison, 15 unanswerable and 10 adversarial; authors are 5 `owner` and 95 `external`. `qa_v1.jsonl` is **frozen**: a test compares its hash, and every later change (new questions, corrected answers) goes to `qa_v2`. The two input files stay as provenance.

Every record has a `split` field: `test` for 20 records chosen at random with seed 20261206, stratified by category (5 factual, 4 numeric, 4 multi_hop, 2 comparison, 3 unanswerable, 2 adversarial), and `dev` for the other 80. The test records are never used for tuning prompts, thresholds or retrieval settings; they are read only for a final report.

`filinglens check-dataset evals/datasets/qa_v1.jsonl` validates the file against the parser output: every quote is found, at most 120 characters, in its declared section and in at least one chunk. All 198 quotes pass. Quotes that occur in several Items (q002, q005, q015, q021, q028, q029, q069, q085, q088) have gold chunks in each of them.

### Changes made to the draft records in increment 3.2

Nine draft records had numbers in `reference_answer` that none of their gold quotes contained (found by running the citation guard over the reference answers). The missing supporting quotes were added, verbatim and at most 120 characters, and `q008`'s answer was rewritten to use the filing's own units (a unit conversion is not accepted by the guard):

| Record | Added quotes | Why |
| --- | --- | --- |
| q003 | undrawn committed lines of credit ($15.0 billion); fixed-rate notes row (2027 - 2054) | numbers 15.0 and 2054 |
| q005 | "a stipulated order entered on March 3, 2026"; "a judgment of $100 million" | numbers 3 and 100 |
| q008 | the two credit facility table rows (5,000 and 10,000) | answer now says "$5,000 million" and "$10,000 million" instead of "$5.0 billion" and "$10.0 billion" |
| q010 | "approximately $500 in IEEPA tariffs" | number 500 |
| q018 | "approximately 82% of our consolidated net sales" (FY2026 and FY2025) | number 82 |
| q019 | the $3.3 billion accrual in fiscal year 2023; "Trial is scheduled for November 2027" | numbers 3.3, 2023, 2027 |
| q020 | "a charge of $0.7 billion related to PhonePe's modification..." | number 0.7 |
| q022 | "received $184, made up of $174 in refunds..." | number 184 |
| q028 | segment operating income row (5,103 and 5,501) | numbers 5103 and 5501 |
| q029 | total revenues row (713,163); operating income row (29,825) | numbers 713163 and 29825 |

Two numbers of the 70 new records are still outside their gold quotes (q073: the prior fiscal year in "FY2025, ended 2025-09-27"; q091: the years 2009, 2015 and 2018 of the review period). They are recorded and explained in `tests/integration/test_guard_local.py`; the records were not changed.
