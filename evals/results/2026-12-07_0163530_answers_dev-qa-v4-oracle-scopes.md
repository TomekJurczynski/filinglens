### qa_v1.jsonl (dev), groq/openai/gpt-oss-120b judged by anthropic/claude-sonnet-5-5, mode hybrid_rerank, commit 0163530

| group | n | faithfulness | correctness | correctness_answered | correctness_answerable | refusal_accuracy | false_refusal_rate | missed_refusal_rate | citation_validity | dropped_citations_per_answer | cost USD |
|---|---|---|---|---|---|---|---|---|---|---|---|
| all | 80 | 0.958 | 0.762 | 0.803 | 0.724 | 0.900 | 0.104 | 0.077 | 0.856 | 0.275 | 1.324 |
| factual | 20 | 0.938 | 0.850 | 0.895 | 0.850 | 0.950 | 0.050 | - | 0.786 | 0.450 | 0.316 |
| numeric | 16 | 1.000 | 0.812 | 0.929 | 0.812 | 0.875 | 0.125 | - | 0.968 | 0.062 | 0.273 |
| multi_hop | 16 | 0.911 | 0.594 | 0.633 | 0.594 | 0.938 | 0.062 | - | 0.762 | 0.625 | 0.322 |
| comparison | 8 | 0.971 | 0.625 | 0.714 | 0.625 | 0.875 | 0.125 | - | 0.889 | 0.250 | 0.216 |
| unanswerable | 12 | 1.000 | 1.000 | - | - | 1.000 | - | 0.000 | 1.000 | 0.000 | 0.091 |
| adversarial | 8 | 1.000 | 0.562 | 0.750 | 0.571 | 0.625 | 0.286 | 1.000 | 1.000 | 0.000 | 0.107 |
| owner | 3 | 0.841 | 0.333 | 0.333 | 0.333 | 1.000 | 0.000 | - | 0.846 | 0.667 | 0.070 |
| external | 77 | 0.963 | 0.779 | 0.828 | 0.742 | 0.896 | 0.109 | 0.077 | 0.857 | 0.260 | 1.254 |

Refusals of answerable questions, by cause:

- guard:no_citations: 3
- guard:number: 3
- guard:quote_not_found: 1
