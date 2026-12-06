"""Gold chunks: which chunks of an index contain a quote of the dataset."""

import re
from collections.abc import Mapping, Sequence

from filinglens.core.schemas import Chunk
from filinglens.evals.dataset import GoldEvidence, QARecord


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


def gold_chunk_ids(evidence: GoldEvidence, chunks: Sequence[Chunk]) -> list[str]:
    """ALL chunks of the same document and section whose normalised text contains the quote.

    A quote can lie in the overlap of two neighbouring chunks, so there may be several; a
    retrieval hit means that any of them is retrieved.
    """
    quote = normalize(evidence.quote)
    return [
        c.chunk_id
        for c in chunks
        if c.doc_id == evidence.doc_id
        and c.section == evidence.section
        and quote in normalize(c.text)
    ]


def resolve_record(record: QARecord, chunks: Sequence[Chunk]) -> list[list[str]]:
    """One list of gold chunk ids per evidence entry; an entry no chunk contains is an error."""
    resolved = [gold_chunk_ids(e, chunks) for e in record.gold_evidence]
    for evidence, ids in zip(record.gold_evidence, resolved, strict=True):
        if not ids:
            raise LookupError(
                f"{record.id}: no chunk of {evidence.doc_id} / {evidence.section} contains "
                f"the quote {evidence.quote!r}"
            )
    return resolved


def unresolved(
    records: Sequence[QARecord], chunks_by_doc: Mapping[str, Sequence[Chunk]]
) -> list[str]:
    """Problems of all records (empty when every quote has at least one gold chunk)."""
    problems: list[str] = []
    for record in records:
        for evidence in record.gold_evidence:
            chunks = chunks_by_doc.get(evidence.doc_id)
            if chunks is None:
                problems.append(f"{record.id}: unknown document {evidence.doc_id}")
            elif not gold_chunk_ids(evidence, chunks):
                problems.append(
                    f"{record.id}: quote not found in {evidence.doc_id} / {evidence.section}: "
                    f"{evidence.quote!r}"
                )
    return problems
