"""One dev question, every step of its retrieval, and the saved answer (no LLM, no network).

For the question: the companies the product would search (company scope, as rung 1), then for
each company every candidate with its rank and score in each stage (vector, BM25, RRF, reranker),
whether it is part of the final context, and whether it contains a gold quote. After that the
context in the order the generator sees it and, with --result, the saved answer, its outcome and
the judge's verdict. Only dev questions can be shown: the test split is not looked at.

Usage: uv run python -I -X utf8 scripts/diagnose_question.py q001 [--result RESULT.json] [--k 6]
"""

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

from filinglens.api.deps import Deps
from filinglens.config import load_settings
from filinglens.core.schemas import Chunk, ScoredChunk
from filinglens.core.scoping import scope_function
from filinglens.evals.dataset import QARecord, load_dataset
from filinglens.evals.gold import normalize
from filinglens.retrieval.retriever import HybridRetriever, RetrievalStages

ROOT = Path(__file__).resolve().parents[1]


def rank_of(chunks: list[ScoredChunk]) -> dict[str, tuple[int, float]]:
    return {h.chunk.chunk_id: (i + 1, h.score) for i, h in enumerate(chunks)}


def gold_tags(record: QARecord, chunk: Chunk) -> list[str]:
    text = normalize(chunk.text)
    return [
        f"G{i + 1}"
        for i, e in enumerate(record.gold_evidence)
        if chunk.doc_id == e.doc_id and normalize(e.quote) in text
    ]


def show_company(record: QARecord, company: str, stages: RetrievalStages) -> None:
    ranks = {
        "vec": rank_of(stages.vector),
        "bm25": rank_of(stages.lexical),
        "rrf": rank_of(stages.fused),
        "rerank": rank_of(stages.reranked),
    }
    final = {h.chunk.chunk_id for h in stages.final}
    print(f"\n## {company}: vector {len(stages.vector)}, BM25 {len(stages.lexical)}, ", end="")
    print(f"fused {len(stages.fused)}, pool {len(stages.pool)}, final {len(stages.final)}")
    print(
        "| chunk | source | vec rank (cos) | bm25 rank | rrf rank | rerank rank (score) "
        "| final | gold |"
    )
    print("|---|---|---|---|---|---|---|---|")
    seen = {h.chunk.chunk_id: h.chunk for h in stages.fused}
    order = sorted(
        seen, key=lambda c: ranks["rerank"].get(c, (999, 0))[0] + ranks["rrf"][c][0] / 1000
    )
    for cid in order:
        v, b, r, rr = (ranks[n].get(cid) for n in ("vec", "bm25", "rrf", "rerank"))
        chunk = seen[cid]
        tags = ",".join(gold_tags(record, chunk))
        vec = f"{v[0]} ({v[1]:.2f})" if v else "-"
        rer = f"{rr[0]} ({rr[1]:.2f})" if rr else "-"
        print(
            f"| {cid[:8]} | {chunk.source_label[:46]} | {vec} | {b[0] if b else '-'} "
            f"| {r[0] if r else '-'} | {rer} | {'yes' if cid in final else ''} | {tags} |"
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("question_id")
    parser.add_argument("--result", type=Path, help="saved answers file (evals/results/*.json)")
    parser.add_argument("--k", type=int, default=6)
    args = parser.parse_args()

    record = next(
        r
        for r in load_dataset(ROOT / "evals" / "datasets" / "qa_v1.jsonl")
        if r.id == args.question_id
    )
    if record.split != "dev":
        sys.exit(f"{record.id} is not a dev question: only dev questions can be diagnosed")

    deps = Deps(load_settings())
    manifest = deps.manifest()
    assert manifest is not None, "no index"
    retriever = deps.retriever(manifest)
    assert isinstance(retriever, HybridRetriever)
    indexed = sorted(manifest.companies)
    scope = scope_function(
        indexed,
        {c: [y for y, _ in deps.periods_of(manifest, c)] for c in indexed},
        per_document=False,
    )
    companies = list(dict.fromkeys(c for c, _ in scope(record.question)))

    print(f"# {record.id} ({record.category}, answerable={record.answerable})")
    print(f"Question: {record.question}")
    print(f"Companies searched: {', '.join(companies)}")
    for i, e in enumerate(record.gold_evidence):
        print(f"G{i + 1} [{e.doc_id}]: {e.quote[:160]}")
    context: list[ScoredChunk] = []
    for company in companies:
        stages = retriever.stages(record.question, company=company, k=args.k)
        show_company(record, company, stages)
        context += stages.final
    print("\n## Context in generator order")
    for h in context:
        tags = ",".join(gold_tags(record, h.chunk))
        print(f"- [{h.chunk.source_label}] score {h.score:.2f} {('GOLD ' + tags) if tags else ''}")
        print(f"  {' '.join(h.chunk.text.split())[:240]}")

    if args.result:
        data: dict[str, Any] = json.loads(args.result.read_text(encoding="utf-8"))
        saved = next((q for q in data["questions"] if q["question_id"] == record.id), None)
        print("\n## Saved answer")
        if saved is None:
            print("(not in this result file)")
        else:
            for key in ("outcome", "refused", "correctness", "faithfulness", "dropped_citations"):
                print(f"{key}: {saved[key]}")
            print(f"reference: {saved['reference'][:300]}")
            print(f"answer: {saved['answer'][:600]}")
            print(f"judge: {saved['correctness_detail'][:300]}")


if __name__ == "__main__":
    main()
