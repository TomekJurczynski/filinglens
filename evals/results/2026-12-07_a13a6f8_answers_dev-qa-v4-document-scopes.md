### qa_v1.jsonl (dev), groq/openai/gpt-oss-120b judged by anthropic/claude-sonnet-5-5, mode hybrid_rerank, commit a13a6f8

| group | n | faithfulness | correctness | correctness_answered | correctness_answerable | refusal_accuracy | false_refusal_rate | missed_refusal_rate | citation_validity | dropped_citations_per_answer | cost USD |
|---|---|---|---|---|---|---|---|---|---|---|---|
| all | 80 | 0.924 | 0.700 | 0.738 | 0.664 | 0.875 | 0.119 | 0.154 | 0.893 | 0.212 | 1.311 |
| factual | 20 | 0.979 | 0.850 | 0.895 | 0.850 | 0.950 | 0.050 | - | 0.829 | 0.350 | 0.323 |
| numeric | 16 | 0.982 | 0.750 | 0.923 | 0.750 | 0.812 | 0.188 | - | 0.974 | 0.062 | 0.270 |
| multi_hop | 16 | 0.846 | 0.406 | 0.464 | 0.406 | 0.875 | 0.125 | - | 0.872 | 0.312 | 0.308 |
| comparison | 8 | 0.958 | 0.375 | 0.500 | 0.375 | 0.750 | 0.250 | - | 0.824 | 0.375 | 0.169 |
| unanswerable | 12 | 0.833 | 0.917 | 0.000 | - | 0.917 | - | 0.083 | 0.909 | 0.083 | 0.103 |
| adversarial | 8 | 0.880 | 0.812 | 0.812 | 0.857 | 0.875 | 0.000 | 1.000 | 1.000 | 0.000 | 0.136 |
| owner | 3 | 0.905 | 0.333 | 0.333 | 0.333 | 1.000 | 0.000 | - | 0.769 | 1.000 | 0.070 |
| external | 77 | 0.925 | 0.714 | 0.759 | 0.680 | 0.870 | 0.125 | 0.154 | 0.904 | 0.182 | 1.241 |

Refusals of answerable questions, by cause:

- guard:no_citations: 1
- guard:number: 2
- guard:quote_not_found: 3
- model: 2
