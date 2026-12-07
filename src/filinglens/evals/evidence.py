"""The evidence an answer was written from, kept with the result so the judge and the human who
rates it see the same text (docs/01, section 9.2).

A row is {"chunk_id", "label", "text", "cited"}: every chunk retrieved for the question, with
`cited` true for the chunks the answer's kept citations point to. Older result files have no such
rows; `rebuild_evidence` retrieves again (local models only, no paid call) and finds the cited
chunks by their label and quote.
"""

from collections.abc import Collection, Sequence
from typing import Any

from filinglens.core.guards import quote_in_text
from filinglens.core.interfaces import Retriever
from filinglens.core.schemas import ScoredChunk
from filinglens.evals.dataset import QARecord

SEPARATOR = " | "


def evidence_rows(hits: Sequence[ScoredChunk], cited_ids: Collection[str]) -> list[dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    for hit in hits:
        chunk = hit.chunk
        rows.setdefault(
            chunk.chunk_id,
            {
                "chunk_id": chunk.chunk_id,
                "label": chunk.source_label,
                "text": chunk.text,
                "cited": chunk.chunk_id in cited_ids,
            },
        )
    return list(rows.values())


def match_cited(rows: list[dict[str, Any]], cited: Sequence[str]) -> int:
    """Mark the rows that the "label | quote" entries of `cited` point to; returns how many of
    the entries were found in the rows."""
    found = 0
    for entry in cited:
        label, _, quote = entry.partition(SEPARATOR)
        for row in rows:
            if row["label"] == label and quote_in_text(quote, row["text"]):
                row["cited"] = True
                found += 1
                break
    return found


def rebuild_evidence(
    record: QARecord,
    retriever: Retriever,
    cited: Sequence[str],
    *,
    mode: str,
    k: int,
) -> tuple[list[dict[str, Any]], int]:
    """The chunks the pipeline retrieves for the question now, with the cited ones marked, and
    how many of the `cited` entries were found among them (fewer than all means the index or the
    retrieval changed since the run)."""
    from filinglens.evals.answers import ScopedRetriever, scopes_for

    scoped = ScopedRetriever(retriever, scopes_for(record))
    retrieval = scoped.retrieve(
        record.question,
        company=", ".join(record.companies),
        k=k,
        mode=mode,  # type: ignore[arg-type]
    )
    rows = evidence_rows(retrieval.chunks, ())
    return rows, match_cited(rows, cited)
