### qa_v1.jsonl (dev), groq/openai/gpt-oss-120b judged by anthropic/claude-sonnet-5-5, mode hybrid_rerank, commit a13a6f8

| group | n | faithfulness | correctness | correctness_answered | correctness_answerable | refusal_accuracy | false_refusal_rate | missed_refusal_rate | citation_validity | dropped_citations_per_answer | cost USD |
|---|---|---|---|---|---|---|---|---|---|---|---|
| all | 80 | 0.941 | 0.700 | 0.698 | 0.649 | 0.925 | 0.075 | 0.077 | 0.911 | 0.163 | 1.249 |
| factual | 20 | 0.974 | 0.850 | 0.895 | 0.850 | 0.950 | 0.050 | - | 0.872 | 0.250 | 0.326 |
| numeric | 16 | 0.944 | 0.750 | 0.800 | 0.750 | 0.938 | 0.062 | - | 1.000 | 0.000 | 0.271 |
| multi_hop | 16 | 0.881 | 0.375 | 0.429 | 0.375 | 0.875 | 0.125 | - | 0.882 | 0.250 | 0.269 |
| comparison | 8 | 0.929 | 0.312 | 0.357 | 0.312 | 0.875 | 0.125 | - | 0.769 | 0.375 | 0.156 |
| unanswerable | 12 | 1.000 | 1.000 | - | - | 1.000 | - | 0.000 | 0.800 | 0.083 | 0.092 |
| adversarial | 8 | 0.958 | 0.812 | 0.812 | 0.857 | 0.875 | 0.000 | 1.000 | 1.000 | 0.000 | 0.136 |
| owner | 3 | 1.000 | 0.333 | 0.500 | 0.333 | 0.667 | 0.333 | - | 1.000 | 0.000 | 0.054 |
| external | 77 | 0.938 | 0.714 | 0.705 | 0.664 | 0.935 | 0.062 | 0.077 | 0.904 | 0.169 | 1.196 |

Refusals of answerable questions, by cause:

- guard:no_citations: 3
- guard:quote_not_found: 1
- model: 1
