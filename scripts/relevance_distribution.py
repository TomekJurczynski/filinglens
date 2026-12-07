"""Best-vector-cosine distributions for the relevance gate (MIN_RELEVANCE_SCORE).

Three groups, each question retrieved per company as the product does (rung 1, hybrid_rerank,
k=6) and scored by the best vector cosine over its companies:

    off_topic    questions that no filing can answer and that are not about the companies'
                 business (list below, fixed before the measurement of the context prefix)
    answerable   the answerable dev questions of qa_v1
    unanswerable the on-topic dev questions of qa_v1 that the filings do not answer

The index is chosen by DATA_DIR / CHROMA_DIR (the production index by default). No LLM, no
network. Usage: uv run python -I -X utf8 scripts/relevance_distribution.py OUT.json
"""

import json
import os
import statistics
import sys
from pathlib import Path
from typing import Any

os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

from filinglens.api.deps import Deps
from filinglens.config import load_settings
from filinglens.evals.dataset import load_dataset

ROOT = Path(__file__).resolve().parents[1]

# (question, companies): generic questions are asked of every indexed company.
OFF_TOPIC: list[tuple[str, list[str]]] = [
    ("What is the capital of France?", []),
    ("How do I bake sourdough bread at home?", []),
    ("Who won the football World Cup in 2018?", []),
    ("Write a poem about the ocean.", []),
    ("What is the boiling point of water at sea level?", []),
    ("Explain how photosynthesis works.", []),
    ("What is the best programming language for beginners?", []),
    ("How tall is Mount Everest?", []),
    ("What is Apple's favourite pizza topping?", ["apple"]),
    ("Which song does Walmart's CEO sing in the shower?", ["walmart"]),
    ("What colour are the eyes of Costco's founder's dog?", ["costco"]),
    ("What will the weather be like in Seattle tomorrow?", []),
]


def main() -> None:
    out = Path(sys.argv[1])
    deps = Deps(load_settings())
    manifest = deps.manifest()
    assert manifest is not None, "no index"
    retriever = deps.retriever(manifest)
    indexed = sorted(manifest.companies)

    def best(question: str, companies: list[str]) -> float:
        return max(
            retriever.retrieve(question, company=c, k=6, mode="hybrid_rerank").best_vector_score
            for c in (companies or indexed)
        )

    rows: list[dict[str, Any]] = [
        {"group": "off_topic", "id": f"off{i:02d}", "cosine": best(q, c)}
        for i, (q, c) in enumerate(OFF_TOPIC)
    ]
    for r in load_dataset(ROOT / "evals" / "datasets" / "qa_v1.jsonl"):
        if r.split != "dev":
            continue
        group = "answerable" if r.answerable else "unanswerable"
        rows.append({"group": group, "id": r.id, "cosine": best(r.question, r.companies)})
    out.write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8")
    for group in ("off_topic", "answerable", "unanswerable"):
        values = sorted(r["cosine"] for r in rows if r["group"] == group)
        print(
            f"{group:13} n={len(values):2} min {values[0]:.3f}  p10 "
            f"{values[len(values) // 10]:.3f}  median {statistics.median(values):.3f}  "
            f"max {values[-1]:.3f}"
        )


if __name__ == "__main__":
    main()
