### qa_v1.jsonl (dev), groq/openai/gpt-oss-120b judged by anthropic/claude-sonnet-5-5, mode hybrid_rerank, commit fbb5e71

| group | n | faithfulness | correctness | correctness_answered | correctness_answerable | refusal_accuracy | false_refusal_rate | missed_refusal_rate | citation_validity | dropped_citations_per_answer | cost USD |
|---|---|---|---|---|---|---|---|---|---|---|---|
| all | 24 | 0.903 | 0.458 | 0.478 | 0.458 | 0.958 | 0.042 | - | 0.796 | 0.417 | 0.512 |
| multi_hop | 16 | 0.860 | 0.500 | 0.500 | 0.500 | 1.000 | 0.000 | - | 0.848 | 0.312 | 0.326 |
| comparison | 8 | 1.000 | 0.375 | 0.429 | 0.375 | 0.875 | 0.125 | - | 0.688 | 0.625 | 0.186 |
| owner | 1 | 0.500 | 0.000 | 0.000 | 0.000 | 1.000 | 0.000 | - | 1.000 | 0.000 | 0.021 |
| external | 23 | 0.921 | 0.478 | 0.500 | 0.478 | 0.957 | 0.043 | - | 0.787 | 0.435 | 0.491 |

Refusals of answerable questions, by cause:

- guard:no_citations: 1
