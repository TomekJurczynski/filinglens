### qa_v1.jsonl (dev), groq/openai/gpt-oss-120b judged by anthropic/claude-sonnet-5-5, mode hybrid_rerank, commit 8fe90ac

| group | n | faithfulness | correctness | refusal_accuracy | false_refusal_rate | missed_refusal_rate | citation_validity | dropped_citations_per_answer | cost USD |
|---|---|---|---|---|---|---|---|---|---|
| all | 80 | 0.928 | 0.550 | 0.700 | 0.358 | 0.000 | 0.844 | 0.250 | 0.768 |
| factual | 20 | 0.880 | 0.600 | 0.900 | 0.100 | - | 0.816 | 0.350 | 0.224 |
| numeric | 16 | 1.000 | 0.531 | 0.562 | 0.438 | - | 0.875 | 0.188 | 0.153 |
| multi_hop | 16 | 0.914 | 0.375 | 0.688 | 0.312 | - | 0.784 | 0.500 | 0.213 |
| comparison | 8 | 1.000 | 0.438 | 0.500 | 0.500 | - | 0.938 | 0.125 | 0.103 |
| unanswerable | 12 | - | 0.958 | 1.000 | - | 0.000 | 0.750 | 0.083 | 0.039 |
| adversarial | 8 | 1.000 | 0.312 | 0.250 | 0.857 | 0.000 | 1.000 | 0.000 | 0.036 |
| owner | 3 | 0.875 | 0.167 | 0.333 | 0.667 | - | 0.375 | 1.667 | 0.025 |
| external | 77 | 0.929 | 0.565 | 0.714 | 0.344 | 0.000 | 0.875 | 0.195 | 0.743 |

Refusals of answerable questions, by cause:

- guard:no_citations: 1
- guard:number: 8
- guard:quote_not_found: 4
- model: 11
- premise corrections the model flagged as refusals (judge >= 0.5): q023, q029, q044, q074, q088
