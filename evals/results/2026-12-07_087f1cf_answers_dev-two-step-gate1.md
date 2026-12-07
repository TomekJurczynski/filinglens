### qa_v1.jsonl (dev), groq/openai/gpt-oss-120b judged by anthropic/claude-sonnet-5-5, mode hybrid_rerank, commit 087f1cf

| group | n | faithfulness | correctness | correctness_answered | correctness_answerable | refusal_accuracy | false_refusal_rate | missed_refusal_rate | citation_validity | dropped_citations_per_answer | cost USD |
|---|---|---|---|---|---|---|---|---|---|---|---|
| all | 24 | 0.910 | 0.396 | 0.475 | 0.396 | 0.833 | 0.167 | - | 0.922 | 0.167 | 0.467 |
| multi_hop | 16 | 0.907 | 0.344 | 0.393 | 0.344 | 0.875 | 0.125 | - | 0.897 | 0.250 | 0.322 |
| comparison | 8 | 0.917 | 0.500 | 0.667 | 0.500 | 0.750 | 0.250 | - | 1.000 | 0.000 | 0.145 |
| owner | 1 | 0.500 | 0.000 | 0.000 | 0.000 | 1.000 | 0.000 | - | 1.000 | 0.000 | 0.025 |
| external | 23 | 0.930 | 0.413 | 0.500 | 0.413 | 0.826 | 0.174 | - | 0.918 | 0.174 | 0.442 |

Refusals of answerable questions, by cause:

- guard:no_citations: 2
- guard:quote_not_found: 1
- model: 1
