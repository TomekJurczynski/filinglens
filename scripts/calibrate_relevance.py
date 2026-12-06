"""Compare two "is there evidence at all" signals on the draft questions (stage 3, MIN_RELEVANCE).

For every question and each of its companies: the best vector cosine, and the best reranker
score among the RRF candidates. Prints the numbers per category. No LLM, no network (local
models only). Usage: uv run python -I -X utf8 scripts/calibrate_relevance.py [dataset.jsonl]
"""

import json
import os
import sys
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

from filinglens.api.deps import Deps
from filinglens.config import load_settings

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    path = (
        Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "evals" / "datasets" / "qa_draft.jsonl"
    )
    deps = Deps(load_settings())
    manifest = deps.manifest()
    assert manifest is not None, "no index: run `filinglens ingest data/raw`"
    retriever = deps.retriever(manifest)
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        cosines, rerank = [], []
        for company in record["companies"]:
            result = retriever.retrieve(
                record["question"], company=company, k=6, mode="hybrid_rerank"
            )
            cosines.append(result.best_vector_score)
            rerank.append(result.chunks[0].score if result.chunks else float("-inf"))
        rows.append(
            {
                "id": record["id"],
                "category": record["category"],
                "answerable": record["answerable"],
                "cosine": max(cosines),
                "rerank": max(rerank),
            }
        )
    print(json.dumps(rows))


if __name__ == "__main__":
    main()
