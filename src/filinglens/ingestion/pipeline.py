"""Ingestion pipeline: parse -> chunk -> embed -> upsert, plus the index manifest."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from filinglens.core.interfaces import VectorStore
from filinglens.core.schemas import Chunk
from filinglens.ingestion.chunker import chunk_filing
from filinglens.ingestion.embeddings import Embedder
from filinglens.ingestion.html_parser import parse_10k_html
from filinglens.ingestion.manifest import CompanyEntry, Manifest

# The three companies of the project; any other ticker falls back to its lower-case form.
KNOWN_COMPANIES = {"AAPL": "apple", "WMT": "walmart", "COST": "costco"}
_DOC_STEM = re.compile(r"^(?P<ticker>[a-z]+)_(?P<form>10-[KQ])_(?P<year>\d{4})$", re.IGNORECASE)


@dataclass(frozen=True)
class IngestResult:
    doc_id: str
    company: str
    chunks: int


def company_for(ticker: str) -> str:
    return KNOWN_COMPANIES.get(ticker.upper(), ticker.lower())


def embed_in_batches(
    embedder: Embedder, texts: Sequence[str], batch_size: int
) -> list[list[float]]:
    vectors: list[list[float]] = []
    for i in range(0, len(texts), batch_size):
        vectors.extend(embedder.embed(texts[i : i + batch_size]))
    return vectors


def ingest_html_file(
    path: Path,
    *,
    store: VectorStore,
    embedder: Embedder,
    size: int,
    overlap: int,
    batch_size: int,
) -> IngestResult:
    """Index one EDGAR filing named like `aapl_10-K_2025.html`. Re-ingesting replaces the
    chunks of the document, so nothing is duplicated and no stale chunk stays behind."""
    match = _DOC_STEM.match(path.stem)
    if not match:
        raise ValueError(f"{path.name}: expected a name like aapl_10-K_2025.html")
    ticker = match["ticker"].upper()
    company = company_for(ticker)
    doc_id = path.stem
    filing = parse_10k_html(path.read_text(encoding="utf-8"))
    chunks: list[Chunk] = chunk_filing(
        filing,
        company=company,
        ticker=ticker,
        doc_id=doc_id,
        doc_type="10-K" if match["form"].upper() == "10-K" else "10-Q",
        size=size,
        overlap=overlap,
    )
    embeddings = embed_in_batches(embedder, [c.text for c in chunks], batch_size)
    store.delete_document(doc_id)
    store.upsert(chunks, embeddings)
    return IngestResult(doc_id, company, len(chunks))


def ingest_folder(
    folder: Path,
    *,
    store: VectorStore,
    embedder: Embedder,
    manifest: Manifest,
    batch_size: int,
) -> list[IngestResult]:
    """Ingest every *.html in the folder and record it in the manifest. Each company's
    `index_version` is bumped once per run, which invalidates its BM25 and answer caches."""
    results = [
        ingest_html_file(
            path,
            store=store,
            embedder=embedder,
            size=manifest.chunk_size,
            overlap=manifest.chunk_overlap,
            batch_size=batch_size,
        )
        for path in sorted(folder.glob("*.html"))
    ]
    for company in sorted({r.company for r in results}):
        entry = manifest.companies.setdefault(company, CompanyEntry())
        entry.index_version += 1
        entry.doc_ids = sorted(
            set(entry.doc_ids) | {r.doc_id for r in results if r.company == company}
        )
    return results
