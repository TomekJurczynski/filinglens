"""Retrieval evaluation: search every question of the dataset and score the rankings.

Each question is searched per DOCUMENT GROUP: the evidence is grouped by `doc_id`, and every
document is searched on its own (restricted to its company and fiscal year) with the same
question text. A comparison of two companies or a year-over-year question is therefore scored
on one ranking per document, and the question score is the mean over its groups.
"""

import hashlib
import subprocess
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from filinglens.config import Settings
from filinglens.core.api_schemas import Mode
from filinglens.core.interfaces import Retriever, VectorStore
from filinglens.evals.dataset import QARecord
from filinglens.evals.gold import gold_chunk_ids
from filinglens.evals.metrics import (
    Aggregate,
    GoldSet,
    QuestionResult,
    aggregate,
    confidence_interval,
    score_question,
    standard_error,
)
from filinglens.ingestion.pipeline import company_for

DEFAULT_DEPTH = 15  # = RERANK_CANDIDATES: the ranking is as deep as the reranker looks


def doc_scope(doc_id: str) -> tuple[str, int]:
    """("walmart", 2026) for "wmt_10-K_2026": the company and fiscal year to search in."""
    ticker, _form, year = doc_id.split("_")
    return company_for(ticker), int(year)


def evidence_by_doc(record: QARecord, store: VectorStore) -> dict[str, list[GoldSet]]:
    """Gold sets per document group, for the chunks of the current index. A quote that no
    chunk contains is an error, never a silent miss."""
    groups: dict[str, list[GoldSet]] = {}
    chunks_of_doc: dict[str, Any] = {}
    for evidence in record.gold_evidence:
        if evidence.doc_id not in chunks_of_doc:
            chunks_of_doc[evidence.doc_id] = store.chunks_of({"doc_id": evidence.doc_id})
        ids = gold_chunk_ids(evidence, chunks_of_doc[evidence.doc_id])
        if not ids:
            raise LookupError(f"{record.id}: no chunk of {evidence.doc_id} has {evidence.quote!r}")
        groups.setdefault(evidence.doc_id, []).append(frozenset(ids))
    return groups


def run_retrieval(
    records: Sequence[QARecord],
    retriever: Retriever,
    store: VectorStore,
    *,
    mode: Mode,
    depth: int = DEFAULT_DEPTH,
) -> list[QuestionResult]:
    """Score the retrieval of every record that has evidence (unanswerable ones are skipped)."""
    results: list[QuestionResult] = []
    for record in records:
        if not record.gold_evidence:
            continue
        groups = evidence_by_doc(record, store)
        rankings: dict[str, list[str]] = {}
        for doc_id in groups:
            company, year = doc_scope(doc_id)
            found = retriever.retrieve(
                record.question, company=company, k=depth, mode=mode, year=year
            )
            rankings[doc_id] = [h.chunk.chunk_id for h in found.chunks]
        scores, group_scores = score_question(rankings, groups)
        results.append(
            QuestionResult(record.id, record.category, record.author, scores, group_scores)
        )
    return results


def quick_hit_rate(
    records: Sequence[QARecord],
    retriever: Retriever,
    store: VectorStore,
    indexed: set[str],
    *,
    mode: Mode,
    n: int = 10,
) -> float | None:
    """Hit@5 of the first `n` dev questions whose gold documents are all indexed, to catch a
    broken index (`reindex`). A question whose quote no chunk holds whole is passed over. `None`
    when no question applies. The test split is never read."""
    hits: list[float] = []
    for record in records:
        docs = {e.doc_id for e in record.gold_evidence}
        if record.split != "dev" or not docs or not docs <= indexed:
            continue
        try:
            [result] = run_retrieval([record], retriever, store, mode=mode, depth=5)
        except LookupError:
            continue
        hits.append(result.scores["hit@5"])
        if len(hits) == n:
            break
    return sum(hits) / len(hits) if hits else None


# --- versioned results -----------------------------------------------------------------------


def dataset_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def git_state() -> dict[str, Any]:
    def run(*args: str) -> str:
        done = subprocess.run(["git", *args], capture_output=True, text=True, check=False)
        return done.stdout.strip()

    return {
        "commit": run("rev-parse", "--short", "HEAD") or "unknown",
        "dirty": bool(run("status", "--porcelain")),
    }


def run_config(settings: Settings, mode: str, depth: int) -> dict[str, Any]:
    return {
        "mode": mode,
        "depth": depth,
        "embed_model": settings.embed_model,
        "embed_revision": settings.embed_model_revision,
        "rerank_model": settings.rerank_model,
        "rerank_revision": settings.rerank_model_revision,
        "chunk_size": settings.chunk_size,
        "chunk_overlap": settings.chunk_overlap,
        "index_schema_version": settings.index_schema_version,
        "rrf_k": settings.rrf_k,
        "top_k_vector": settings.top_k_vector,
        "top_k_bm25": settings.top_k_bm25,
        "rerank_candidates": settings.rerank_candidates,
    }


def _aggregate_json(summary: dict[str, dict[str, Aggregate]]) -> dict[str, Any]:
    return {
        part: {name: {"n": agg.n, **agg.means} for name, agg in rows.items()}
        for part, rows in summary.items()
    }


INTERVAL_METRICS = ("hit@5", "mrr")


def retrieval_intervals(results: Sequence[QuestionResult]) -> dict[str, list[float]]:
    """95% interval of Hit@5 and MRR over the questions of one group, as [low, high]."""
    found = {m: confidence_interval([r.scores[m] for r in results]) for m in INTERVAL_METRICS}
    return {m: [i[0], i[1]] for m, i in found.items() if i}


def result_document(
    results: Sequence[QuestionResult],
    *,
    dataset: Path,
    split: str,
    config: dict[str, Any],
    tag: str,
) -> dict[str, Any]:
    summary = _aggregate_json(aggregate(results))
    summary["standard_error"] = {
        name: standard_error([r.scores[name] for r in results])
        for name in (results[0].scores.values if results else {})
        if name in ("mrr", "hit@5", "recall@5")
    }
    summary["intervals"] = {
        "overall": retrieval_intervals(results),
        "category": {
            c: retrieval_intervals([r for r in results if r.category == c])
            for c in sorted({r.category for r in results})
        },
    }
    return {
        "kind": "retrieval",
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git": git_state(),
        "tag": tag,
        "dataset": {"file": dataset.name, "sha256": dataset_sha256(dataset), "split": split},
        "config": config,
        "metrics": summary,
        "questions": [
            {
                "id": r.question_id,
                "category": r.category,
                "author": r.author,
                "scores": dict(r.scores.values),
                "groups": {d: dict(s.values) for d, s in r.groups.items()},
            }
            for r in results
        ],
    }


COLUMNS = (
    "hit@1",
    "hit@3",
    "hit@5",
    "hit@6",
    "hit@10",
    "mrr",
    "recall@5",
    "recall@10",
    "precision@5",
)


def markdown_table(document: dict[str, Any]) -> str:
    cfg, metrics = document["config"], document["metrics"]
    title = (
        f"{document['dataset']['file']} ({document['dataset']['split']}), mode {cfg['mode']}, "
        f"chunk {cfg['chunk_size']}/{cfg['chunk_overlap']}, commit {document['git']['commit']}"
    )
    header = "| group | n | " + " | ".join(COLUMNS) + " |\n|---|---|" + "---|" * len(COLUMNS)
    lines = [f"### {title}", "", header]
    for part in ("overall", "category", "author"):
        for name, row in metrics[part].items():
            cells = " | ".join(f"{row[c]:.3f}" for c in COLUMNS)
            lines.append(f"| {name} | {row['n']} | {cells} |")
    if "intervals" in metrics:
        lines += [
            "",
            "95% intervals of the means (Wilson for 0/1 values, bootstrap otherwise):",
            "",
        ]
        lines += ["| group | n | hit@5 | mrr |", "|---|---|---|---|"]
        groups = [("all", metrics["overall"]["all"], metrics["intervals"]["overall"])] + [
            (c, metrics["category"][c], i) for c, i in metrics["intervals"]["category"].items()
        ]
        for name, row, interval in groups:
            cells = " | ".join(
                f"{row[m]:.2f} [{interval[m][0]:.2f}, {interval[m][1]:.2f}]"
                if m in interval
                else "-"
                for m in INTERVAL_METRICS
            )
            lines.append(f"| {name} | {row['n']} | {cells} |")
    return "\n".join(lines) + "\n"
