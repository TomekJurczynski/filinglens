### qa_v1.jsonl (dev), groq/openai/gpt-oss-120b judged by anthropic/claude-sonnet-5-5, mode hybrid_rerank, commit feaa486

| group | n | faithfulness | correctness | correctness_answered | correctness_answerable | refusal_accuracy | false_refusal_rate | missed_refusal_rate | citation_validity | dropped_citations_per_answer | cost USD |
|---|---|---|---|---|---|---|---|---|---|---|---|
| all | 80 | 0.727 | 0.671 | 0.852 | 0.614 | 0.722 | 0.333 | 0.000 | 0.816 | 0.316 | 0.624 |
| factual | 20 | 0.788 | 0.775 | 0.912 | 0.775 | 0.850 | 0.150 | - | 0.675 | 0.650 | 0.166 |
| numeric | 16 | 0.864 | 0.656 | 1.000 | 0.656 | 0.625 | 0.375 | - | 0.966 | 0.062 | 0.124 |
| multi_hop | 16 | 0.702 | 0.500 | 0.625 | 0.500 | 0.800 | 0.200 | - | 0.750 | 0.600 | 0.134 |
| comparison | 8 | 0.667 | 0.438 | 0.875 | 0.438 | 0.500 | 0.500 | - | 0.867 | 0.250 | 0.069 |
| unanswerable | 12 | 0.000 | 0.958 | - | - | 1.000 | - | 0.000 | 1.000 | 0.000 | 0.078 |
| adversarial | 8 | 0.333 | 0.562 | 1.000 | 0.500 | 0.250 | 0.857 | 0.000 | 1.000 | 0.000 | 0.051 |
| owner | 3 | 0.600 | 0.000 | 0.000 | 0.000 | 0.333 | 0.667 | - | 0.444 | 1.667 | 0.022 |
| external | 77 | 0.730 | 0.697 | 0.872 | 0.643 | 0.737 | 0.317 | 0.000 | 0.843 | 0.263 | 0.602 |

Refusals of answerable questions, by cause:

- guard:number: 7
- guard:quote_not_found: 4
- model: 11
- premise corrections the model flagged as refusals (judge >= 0.5): q015, q029, q034, q074
