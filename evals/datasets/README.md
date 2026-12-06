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

### TODO: table-row quotes

6 quotes are table rows written with `|` between cells (for example `Operating income | 29,825 | 29,348 | 27,012 |`): `q002`, `q003` (2), `q021`, `q023`, `q028`. Their format is intentionally left as is. Normalize them once the HTML parser (stage 1) defines the table text format. Details are in `docs/edgar-notes.md`.
