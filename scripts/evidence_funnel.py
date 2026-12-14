"""Where does the gold evidence die? Coverage of the gold quotes at every stage of retrieval.

For every answerable dev question (the test split is never touched) the rung 1 way: one retrieval
per company named in the question, any fiscal year, hybrid_rerank, with the REAL settings of the
product (vector top 20, BM25 top 20, RRF, a pool of 15 for the reranker, 6 chunks to the model).
A gold evidence entry (document, quote) is covered at a stage when a chunk of that document that
contains the quote is in that stage's list. Stages:

    index           some chunk of the document contains the quote (chunking did not cut it)
    vector top 20   the vector candidates
    BM25 top 20     the lexical candidates
    either list     the union of the two candidate lists
    RRF pool 15     what the reranker sees
    reranker top 10 the reranked pool, first 10
    final context   the reranked pool, first 6 (what the generator sees)

Every entry that is missing from the final context gets ONE cause, the first rule that applies:

    chunk_cut        no single chunk holds the quote, but two neighbouring chunks together do
    not_in_index     no chunk of the document holds the quote at all (other reason)
    not_searched     the document's company was not among the companies searched for the question
    no_candidate     the quote is in neither candidate list (its best rank in a 500-deep list
                     of each kind is reported, so a deeper list can be judged)
    cut_by_rrf       it is a candidate, but not in the pool of 15 after RRF
    cut_by_reranker  it is in the pool, but the reranker did not put it in the first 6

Also reported: the same-text chunks (the same paragraph of two fiscal years) that share the final
context. No LLM, no judge, no network (local models only), no fix is proposed here.

Usage: uv run python -I -X utf8 scripts/evidence_funnel.py OUT.json
"""

import json
import os
import statistics
import sys
from collections import defaultdict
from itertools import pairwise
from pathlib import Path
from typing import Any

os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

from filinglens.api.deps import Deps
from filinglens.config import load_settings
from filinglens.core.schemas import Chunk, ScoredChunk
from filinglens.core.scoping import scope_function
from filinglens.evals.dataset import load_dataset
from filinglens.evals.gold import normalize
from filinglens.retrieval.bm25_index import Bm25Provider
from filinglens.retrieval.retriever import HybridRetriever

ROOT = Path(__file__).resolve().parents[1]
DEEP = 500
STAGES = [
    "index",
    "vector",
    "bm25",
    "either",
    "pool",
    "rerank10",
    "final",
    "final_any_doc",
]
STAGE_LABELS = {
    "index": "some chunk holds the quote",
    "vector": "vector top 20",
    "bm25": "BM25 top 20",
    "either": "either list (union)",
    "pool": "RRF pool 15 (to the reranker)",
    "rerank10": "reranker top 10",
    "final": "final context (reranker top 6)",
    "final_any_doc": "final context, any document (as budget_coverage)",
}
CAUSES = [
    "chunk_cut",
    "not_in_index",
    "not_searched",
    "no_candidate",
    "cut_by_rrf",
    "cut_by_reranker",
]
BUCKETS = [(20, "21-50", 50), (50, "51-100", 100), (100, "101-500", DEEP)]


def holds(chunk: Chunk, doc_id: str, quote: str) -> bool:
    return chunk.doc_id == doc_id and quote in normalize(chunk.text)


def spans_boundary(chunks: list[Chunk], doc_id: str, quote: str) -> bool:
    """The quote is in no chunk, but in two neighbours of the same section put together."""
    by_section: dict[str | None, list[Chunk]] = defaultdict(list)
    for c in chunks:
        if c.doc_id == doc_id:
            by_section[c.section].append(c)
    for group in by_section.values():
        group.sort(key=lambda c: c.paragraph or 0)
        for a, b in pairwise(group):
            if quote in normalize(a.text + " " + b.text):
                return True
    return False


def best_rank(lists: list[ScoredChunk], ids: set[str]) -> int | None:
    for i, h in enumerate(lists):
        if h.chunk.chunk_id in ids:
            return i + 1
    return None


def bucket(rank: int | None) -> str:
    if rank is None:
        return f">{DEEP} or no match"
    for low, name, high in BUCKETS:
        if low < rank <= high:
            return name
    return "<=20"


def group_of(category: str) -> str:
    return category if category in ("multi_hop", "comparison") else "others"


def main() -> None:
    settings = load_settings()
    deps = Deps(settings)
    manifest = deps.manifest()
    assert manifest is not None, "no index"
    production = deps.retriever(manifest)
    assert isinstance(production, HybridRetriever)
    store = deps.store(manifest)
    deep = HybridRetriever(
        store,
        deps.embedder,
        Bm25Provider(store),
        {n: e.index_version for n, e in manifest.companies.items()},
        rrf_k=settings.rrf_k,
        top_k_vector=DEEP,
        top_k_bm25=DEEP,
    )
    indexed = sorted(manifest.companies)
    scope = scope_function(
        indexed,
        {c: [y for y, _ in deps.periods_of(manifest, c)] for c in indexed},
        per_document=False,
    )
    all_chunks: dict[str, list[Chunk]] = {c: store.chunks_of({"company": c}) for c in indexed}
    company_of_doc = {ch.doc_id: c for c, chunks in all_chunks.items() for ch in chunks}

    entries: list[dict[str, Any]] = []
    dup_rows: list[dict[str, Any]] = []
    for record in load_dataset(ROOT / "evals" / "datasets" / "qa_v1.jsonl"):
        if record.split != "dev" or not record.answerable:
            continue
        searched = list(dict.fromkeys(c for c, _ in scope(record.question)))
        stages = {
            c: production.stages(record.question, company=c, k=settings.top_k_final)
            for c in searched
        }
        deep_stages = {
            c: deep.stages(record.question, company=c, k=6, mode="hybrid") for c in searched
        }
        final_texts: list[str] = []
        for c in searched:
            final_texts += [normalize(h.chunk.text) for h in stages[c].final]
        dup_rows.append(
            {
                "id": record.id,
                "group": group_of(record.category),
                "final": len(final_texts),
                "same_text": len(final_texts) - len(set(final_texts)),
            }
        )

        def ids_in(name: str, stages_by_company: dict[str, Any] = stages) -> set[str]:
            out: set[str] = set()
            for s in stages_by_company.values():
                lst = {
                    "vector": s.vector,
                    "bm25": s.lexical,
                    "pool": s.pool,
                    "rerank10": s.reranked[:10],
                    "final": s.final,
                }[name]
                out |= {h.chunk.chunk_id for h in lst}
            return out

        sets = {n: ids_in(n) for n in ("vector", "bm25", "pool", "rerank10", "final")}
        sets["either"] = sets["vector"] | sets["bm25"]
        final_chunks = [h.chunk for s in stages.values() for h in s.final]
        for number, e in enumerate(record.gold_evidence, 1):
            quote = normalize(e.quote)
            company = company_of_doc.get(e.doc_id)
            doc_chunks = all_chunks.get(company or "", [])
            gold_ids = {c.chunk_id for c in doc_chunks if holds(c, e.doc_id, quote)}
            row: dict[str, Any] = {
                "id": record.id,
                "entry": number,
                "group": group_of(record.category),
                "doc_id": e.doc_id,
                "covered": {"index": bool(gold_ids)},
            }
            for name, members in sets.items():
                row["covered"][name] = bool(gold_ids & members)
            row["covered"]["final_any_doc"] = any(quote in normalize(c.text) for c in final_chunks)
            cause = None
            rank_bucket = None
            if not row["covered"]["final"]:
                if not gold_ids:
                    cause = (
                        "chunk_cut"
                        if spans_boundary(doc_chunks, e.doc_id, quote)
                        else "not_in_index"
                    )
                elif company not in searched:
                    cause = "not_searched"
                elif not row["covered"]["either"]:
                    cause = "no_candidate"
                    ranks = [
                        r
                        for r in (
                            best_rank(deep_stages[company].vector, gold_ids),
                            best_rank(deep_stages[company].lexical, gold_ids),
                        )
                        if r is not None
                    ]
                    rank_bucket = bucket(min(ranks) if ranks else None)
                elif not row["covered"]["pool"]:
                    cause = "cut_by_rrf"
                else:
                    cause = "cut_by_reranker"
            row["cause"], row["rank_bucket"] = cause, rank_bucket
            entries.append(row)
    Path(sys.argv[1]).write_text(
        json.dumps({"entries": entries, "same_text": dup_rows}, indent=1) + "\n", encoding="utf-8"
    )
    report(entries, dup_rows)


def report(entries: list[dict[str, Any]], dup_rows: list[dict[str, Any]]) -> None:
    groups = ["multi_hop", "comparison", "others", "all"]

    def pick(group: str) -> list[dict[str, Any]]:
        return [e for e in entries if group == "all" or e["group"] == group]

    def questions(group: str) -> list[str]:
        return sorted({e["id"] for e in pick(group)})

    print("Coverage of gold entries by stage (share of entries; mean per question in brackets):")
    print("| stage | " + " | ".join(groups) + " |")
    print("|---|" + "---|" * len(groups))
    print(
        "| entries / questions | "
        + " | ".join(f"{len(pick(g))} / {len(questions(g))}" for g in groups)
        + " |"
    )
    for stage in STAGES:
        cells = []
        for g in groups:
            sel = pick(g)
            share = sum(e["covered"][stage] for e in sel) / len(sel)
            per_q = [
                statistics.mean(e["covered"][stage] for e in sel if e["id"] == q)
                for q in questions(g)
            ]
            cells.append(f"{share:.2f} ({statistics.mean(per_q):.2f})")
        print(f"| {STAGE_LABELS[stage]} | " + " | ".join(cells) + " |")

    print("\nCause of every gold entry missing from the final context (entries):")
    print("| cause | " + " | ".join(groups) + " | example questions |")
    print("|---|" + "---|" * (len(groups) + 1))
    missed = {g: [e for e in pick(g) if e["cause"]] for g in groups}
    print(
        "| entries missing from the final context | "
        + " | ".join(str(len(missed[g])) for g in groups)
        + " | |"
    )
    for cause in CAUSES:
        counts = [sum(e["cause"] == cause for e in missed[g]) for g in groups]
        examples = list(dict.fromkeys(e["id"] for e in missed["all"] if e["cause"] == cause))[:3]
        cells = [
            f"{c} ({c / len(missed[g]) * 100:.0f}%)" if missed[g] else "0"
            for c, g in zip(counts, groups, strict=True)
        ]
        print(f"| {cause} | " + " | ".join(cells) + f" | {', '.join(examples) or '-'} |")
    print("\nWhere the 'no_candidate' entries sit in a 500-deep list (best of vector and BM25):")
    print("| best rank | " + " | ".join(groups) + " |")
    print("|---|" + "---|" * len(groups))
    names = [n for _, n, _ in BUCKETS] + [f">{DEEP} or no match"]
    for name in names:
        counts = [
            sum(e["cause"] == "no_candidate" and e["rank_bucket"] == name for e in pick(g))
            for g in groups
        ]
        print(f"| {name} | " + " | ".join(str(c) for c in counts) + " |")

    print("\nSame-text chunks in the final context (the same paragraph of two fiscal years):")
    print("| group | questions | with a pair | mean slots lost to a copy | mean final size |")
    print("|---|---|---|---|---|")
    for g in groups:
        sel = [d for d in dup_rows if g == "all" or d["group"] == g]
        print(
            f"| {g} | {len(sel)} | {sum(d['same_text'] > 0 for d in sel)} "
            f"| {statistics.mean(d['same_text'] for d in sel):.2f} "
            f"| {statistics.mean(d['final'] for d in sel):.1f} |"
        )


if __name__ == "__main__":
    main()
