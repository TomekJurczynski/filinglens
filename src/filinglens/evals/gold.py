"""Gold chunks: which chunks of an index contain a quote of the dataset."""

import re
from collections.abc import Mapping, Sequence

from filinglens.core.schemas import Chunk
from filinglens.evals.dataset import GoldEvidence, QARecord


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


def _containing(evidence: GoldEvidence, chunks: Sequence[Chunk]) -> list[Chunk]:
    quote = normalize(evidence.quote)
    return [c for c in chunks if c.doc_id == evidence.doc_id and quote in normalize(c.text)]


def gold_chunk_ids(evidence: GoldEvidence, chunks: Sequence[Chunk]) -> list[str]:
    """ALL chunks of the document whose normalised text contains the quote, in any section.

    The section of the evidence is only a hint for the person labeling (and is checked by
    `section_mismatches`): the same sentence can appear in several Items, and each of those
    chunks is equally good evidence. A quote can also lie in the overlap of two neighbouring
    chunks. A retrieval hit means that any of them is retrieved.
    """
    return [c.chunk_id for c in _containing(evidence, chunks)]


def chunk_sections(evidence: GoldEvidence, chunks: Sequence[Chunk]) -> list[str]:
    """Sections (sorted) of the document in which the quote occurs."""
    return sorted({c.section or "" for c in _containing(evidence, chunks)})


def resolve_record(record: QARecord, chunks: Sequence[Chunk]) -> list[list[str]]:
    """One list of gold chunk ids per evidence entry; an entry no chunk contains is an error."""
    resolved = [gold_chunk_ids(e, chunks) for e in record.gold_evidence]
    for evidence, ids in zip(record.gold_evidence, resolved, strict=True):
        if not ids:
            raise LookupError(
                f"{record.id}: no chunk of {evidence.doc_id} contains the quote {evidence.quote!r}"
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
                    f"{record.id}: quote not found in {evidence.doc_id}: {evidence.quote!r}"
                )
    return problems


def section_mismatches(
    records: Sequence[QARecord], chunks_by_doc: Mapping[str, Sequence[Chunk]]
) -> list[str]:
    """Evidence whose declared section does not contain the quote."""
    problems: list[str] = []
    for record in records:
        for evidence in record.gold_evidence:
            sections = chunk_sections(evidence, chunks_by_doc.get(evidence.doc_id, []))
            if sections and evidence.section not in sections:
                problems.append(
                    f"{record.id}: declared section {evidence.section}, but the quote is in "
                    f"{', '.join(sections)} of {evidence.doc_id}: {evidence.quote!r}"
                )
    return problems


def multi_section(
    records: Sequence[QARecord], chunks_by_doc: Mapping[str, Sequence[Chunk]]
) -> dict[str, list[str]]:
    """Records whose quotes occur in more than one Item (their gold chunks span all of them)."""
    found: dict[str, set[str]] = {}
    for record in records:
        for evidence in record.gold_evidence:
            sections = chunk_sections(evidence, chunks_by_doc.get(evidence.doc_id, []))
            if len(sections) > 1:
                found.setdefault(record.id, set()).update(sections)
    return {k: sorted(v) for k, v in found.items()}
