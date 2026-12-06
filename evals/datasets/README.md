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

### `gold_chunk_ids`

`gold_chunk_ids` are not stored in the dataset. For a given index they are computed as **all** chunks (of the same document and section) whose normalized text contains the quote. A quote can lie in the overlap of two neighbouring chunks, so there may be more than one. A retrieval hit means that **any** of them is retrieved; Recall@k counts a gold evidence entry as found once at least one of its chunks is in the top k. The chunker guarantees that every quote of up to 120 characters from one section is whole inside at least one chunk (checked for 600, 900 and 1200 characters in `tests/integration/test_gold_evidence_local.py`).
