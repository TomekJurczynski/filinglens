### qa_v1.jsonl (dev), groq/openai/gpt-oss-120b judged by anthropic/claude-sonnet-5-5, mode hybrid_rerank, commit 8d67e26

| group | n | faithfulness | correctness | correctness_answered | correctness_answerable | refusal_accuracy | false_refusal_rate | missed_refusal_rate | citation_validity | dropped_citations_per_answer | cost USD |
|---|---|---|---|---|---|---|---|---|---|---|---|
| all | 80 | 0.962 | 0.613 | 0.829 | 0.537 | 0.675 | 0.388 | 0.000 | 0.810 | 0.338 | 0.622 |
| factual | 20 | 0.946 | 0.725 | 0.853 | 0.725 | 0.850 | 0.150 | - | 0.750 | 0.500 | 0.181 |
| numeric | 16 | 1.000 | 0.469 | 0.938 | 0.469 | 0.500 | 0.500 | - | 0.846 | 0.250 | 0.112 |
| multi_hop | 16 | 0.908 | 0.344 | 0.611 | 0.344 | 0.562 | 0.438 | - | 0.721 | 0.750 | 0.157 |
| comparison | 8 | 0.938 | 0.562 | 0.900 | 0.562 | 0.625 | 0.375 | - | 0.944 | 0.125 | 0.098 |
| unanswerable | 12 | 1.000 | 1.000 | - | - | 1.000 | - | 0.000 | 1.000 | 0.000 | 0.036 |
| adversarial | 8 | 1.000 | 0.625 | 1.000 | 0.571 | 0.375 | 0.714 | 0.000 | 1.000 | 0.000 | 0.038 |
| owner | 3 | 1.000 | 0.167 | 0.500 | 0.167 | 0.333 | 0.667 | - | 0.286 | 1.667 | 0.022 |
| external | 77 | 0.962 | 0.630 | 0.838 | 0.555 | 0.688 | 0.375 | 0.000 | 0.837 | 0.286 | 0.600 |

Refusals of answerable questions, by cause:

- guard:number: 13
- guard:quote_not_found: 5
- model: 8
- premise corrections the model flagged as refusals (judge >= 0.5): q029, q074
