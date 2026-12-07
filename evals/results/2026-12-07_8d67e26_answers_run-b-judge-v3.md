### qa_v1.jsonl (dev), groq/openai/gpt-oss-120b judged by anthropic/claude-sonnet-5-5, mode hybrid_rerank, commit 8d67e26

| group | n | faithfulness | correctness | correctness_answered | correctness_answerable | refusal_accuracy | false_refusal_rate | missed_refusal_rate | citation_validity | dropped_citations_per_answer | cost USD |
|---|---|---|---|---|---|---|---|---|---|---|---|
| all | 80 | 0.940 | 0.703 | 0.791 | 0.652 | 0.810 | 0.197 | 0.154 | 0.821 | 0.316 | 0.676 |
| factual | 20 | 0.915 | 0.825 | 0.868 | 0.825 | 0.950 | 0.050 | - | 0.732 | 0.550 | 0.180 |
| numeric | 16 | 0.974 | 0.656 | 0.955 | 0.656 | 0.688 | 0.312 | - | 0.840 | 0.250 | 0.125 |
| multi_hop | 16 | 0.886 | 0.500 | 0.577 | 0.500 | 0.867 | 0.133 | - | 0.850 | 0.400 | 0.153 |
| comparison | 8 | 1.000 | 0.438 | 0.700 | 0.438 | 0.625 | 0.375 | - | 0.778 | 0.500 | 0.071 |
| unanswerable | 12 | 0.938 | 1.000 | 1.000 | - | 0.917 | - | 0.083 | 1.000 | 0.000 | 0.080 |
| adversarial | 8 | 1.000 | 0.688 | 0.750 | 0.714 | 0.625 | 0.286 | 1.000 | 1.000 | 0.000 | 0.067 |
| owner | 3 | 0.867 | 0.500 | 0.500 | 0.500 | 1.000 | 0.000 | - | 0.333 | 2.000 | 0.039 |
| external | 77 | 0.944 | 0.711 | 0.808 | 0.659 | 0.803 | 0.206 | 0.154 | 0.855 | 0.250 | 0.637 |

Refusals of answerable questions, by cause:

- guard:number: 4
- guard:quote_not_found: 3
- model: 6
- premise corrections the model flagged as refusals (judge >= 0.5): q029
