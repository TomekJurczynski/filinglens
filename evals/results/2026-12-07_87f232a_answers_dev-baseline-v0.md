### qa_v1.jsonl (dev), groq/openai/gpt-oss-120b judged by anthropic/claude-sonnet-5-5, mode hybrid_rerank, commit 87f232a

| group | n | faithfulness | correctness | refusal_accuracy | false_refusal_rate | missed_refusal_rate | citation_validity | dropped_citations_per_answer | cost USD |
|---|---|---|---|---|---|---|---|---|---|
| all | 80 | 0.946 | 0.530 | 0.701 | 0.364 | 0.000 | 0.815 | 0.328 | 0.524 |
| factual | 20 | 0.890 | 0.529 | 0.824 | 0.176 | - | 0.735 | 0.529 | 0.152 |
| numeric | 16 | 1.000 | 0.583 | 0.667 | 0.333 | - | 0.900 | 0.167 | 0.098 |
| multi_hop | 16 | 0.939 | 0.167 | 0.500 | 0.500 | - | 0.697 | 0.833 | 0.107 |
| comparison | 8 | 1.000 | 0.438 | 0.625 | 0.375 | - | 0.944 | 0.125 | 0.098 |
| unanswerable | 12 | - | 1.000 | 1.000 | - | 0.000 | 1.000 | 0.000 | 0.033 |
| adversarial | 8 | 1.000 | 0.429 | 0.429 | 0.667 | 0.000 | 1.000 | 0.000 | 0.035 |
| owner | 3 | 0.833 | 0.167 | 0.333 | 0.667 | - | 0.286 | 1.667 | 0.022 |
| external | 77 | 0.949 | 0.547 | 0.719 | 0.346 | 0.000 | 0.848 | 0.266 | 0.503 |
