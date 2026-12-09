### qa_v1.jsonl (test), groq/openai/gpt-oss-120b judged by anthropic/claude-sonnet-5-5, mode hybrid_rerank, commit 1fe76de

| group | n | faithfulness | correctness | correctness_answered | correctness_answerable | refusal_accuracy | false_refusal_rate | missed_refusal_rate | citation_validity | dropped_citations_per_answer | cost USD |
|---|---|---|---|---|---|---|---|---|---|---|---|
| all | 20 | 0.959 | 0.700 | 0.688 | 0.647 | 0.950 | 0.059 | 0.000 | 0.900 | 0.200 | 0.351 |
| multi_hop | 4 | 0.950 | 0.625 | 0.625 | 0.625 | 1.000 | 0.000 | - | 0.909 | 0.250 | 0.076 |
| comparison | 2 | 1.000 | 0.500 | 0.500 | 0.500 | 1.000 | 0.000 | - | 1.000 | 0.000 | 0.053 |
| factual | 5 | 1.000 | 0.800 | 1.000 | 0.800 | 0.800 | 0.200 | - | 0.889 | 0.200 | 0.084 |
| adversarial | 2 | 0.750 | 0.500 | 0.500 | 0.500 | 1.000 | 0.000 | - | 0.800 | 0.500 | 0.038 |
| unanswerable | 3 | 1.000 | 1.000 | - | - | 1.000 | - | 0.000 | 1.000 | 0.000 | 0.022 |
| numeric | 4 | 1.000 | 0.625 | 0.625 | 0.625 | 1.000 | 0.000 | - | 0.889 | 0.250 | 0.078 |
| owner | 2 | 1.000 | 0.250 | 0.250 | 0.250 | 1.000 | 0.000 | - | 1.000 | 0.000 | 0.044 |
| external | 18 | 0.953 | 0.750 | 0.750 | 0.700 | 0.944 | 0.067 | 0.000 | 0.882 | 0.222 | 0.306 |

95% intervals (Wilson for shares, bootstrap for means; n is small, read them as wide):

| group | n | faithfulness | faithful_answers | correctness | refusal_accuracy |
|---|---|---|---|---|---|
| all | 20 | 0.96 [0.89, 1.00] | 0.88 [0.66, 0.97] | 0.70 [0.53, 0.88] | 0.95 [0.76, 0.99] |
| multi_hop | 4 | 0.95 [0.85, 1.00] | 0.75 [0.30, 0.95] | 0.62 [0.50, 0.88] | 1.00 [0.51, 1.00] |
| comparison | 2 | 1.00 [0.34, 1.00] | 1.00 [0.34, 1.00] | 0.50 [0.09, 0.91] | 1.00 [0.34, 1.00] |
| factual | 5 | 1.00 [0.51, 1.00] | 1.00 [0.51, 1.00] | 0.80 [0.38, 0.96] | 0.80 [0.38, 0.96] |
| adversarial | 2 | 0.75 [0.50, 1.00] | 0.50 [0.09, 0.91] | 0.50 [0.09, 0.91] | 1.00 [0.34, 1.00] |
| unanswerable | 3 | 1.00 [0.21, 1.00] | 1.00 [0.21, 1.00] | 1.00 [0.44, 1.00] | 1.00 [0.44, 1.00] |
| numeric | 4 | 1.00 [0.51, 1.00] | 1.00 [0.51, 1.00] | 0.62 [0.25, 1.00] | 1.00 [0.51, 1.00] |

Wrongly refused: 1 of 17 answerable. Answered although there is no answer: 0 of 3.

Refusals of answerable questions, by cause:

- guard:no_citations: 1
