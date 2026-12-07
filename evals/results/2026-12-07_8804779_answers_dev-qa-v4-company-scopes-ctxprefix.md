### qa_v1.jsonl (dev), groq/openai/gpt-oss-120b judged by anthropic/claude-sonnet-5-5, mode hybrid_rerank, commit 8804779

| group | n | faithfulness | correctness | correctness_answered | correctness_answerable | refusal_accuracy | false_refusal_rate | missed_refusal_rate | citation_validity | dropped_citations_per_answer | cost USD |
|---|---|---|---|---|---|---|---|---|---|---|---|
| all | 80 | 0.947 | 0.700 | 0.733 | 0.649 | 0.887 | 0.119 | 0.077 | 0.879 | 0.212 | 1.142 |
| factual | 20 | 1.000 | 0.850 | 0.895 | 0.850 | 0.950 | 0.050 | - | 0.833 | 0.300 | 0.324 |
| numeric | 16 | 0.983 | 0.844 | 0.900 | 0.844 | 0.938 | 0.062 | - | 1.000 | 0.000 | 0.257 |
| multi_hop | 16 | 0.847 | 0.469 | 0.536 | 0.469 | 0.875 | 0.125 | - | 0.758 | 0.500 | 0.253 |
| comparison | 8 | 1.000 | 0.250 | 0.333 | 0.250 | 0.750 | 0.250 | - | 0.800 | 0.375 | 0.132 |
| unanswerable | 12 | 1.000 | 1.000 | - | - | 1.000 | - | 0.000 | 1.000 | 0.000 | 0.073 |
| adversarial | 8 | 0.833 | 0.500 | 0.667 | 0.500 | 0.625 | 0.286 | 1.000 | 1.000 | 0.000 | 0.103 |
| owner | 3 | 0.800 | 0.333 | 0.333 | 0.333 | 1.000 | 0.000 | - | 0.818 | 0.667 | 0.058 |
| external | 77 | 0.954 | 0.714 | 0.754 | 0.664 | 0.883 | 0.125 | 0.077 | 0.884 | 0.195 | 1.084 |

Refusals of answerable questions, by cause:

- guard:no_citations: 3
- guard:number: 2
- guard:quote_not_found: 3
