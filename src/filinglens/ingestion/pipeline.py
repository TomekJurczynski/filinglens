"""Ingestion pipeline: parse -> chunk -> embed -> upsert, plus the index manifest."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from filinglens.core.interfaces import VectorStore
from filinglens.core.schemas import Chunk
from filinglens.ingestion.chunker import chunk_filing, chunk_pdf
from filinglens.ingestion.embeddings import Embedder
from filinglens.ingestion.html_parser import parse_10k_html
from filinglens.ingestion.manifest import CompanyEntry, Manifest
from filinglens.ingestion.pdf_parser import parse_pdf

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


def ticker_for(company: str) -> str:
    """The reverse of `company_for`."""
    return next((t for t, c in KNOWN_COMPANIES.items() if c == company), company.upper())


def embed_in_batches(
    embedder: Embedder, texts: Sequence[str], batch_size: int
) -> list[list[float]]:
    vectors: list[list[float]] = []
    for i in range(0, len(texts), batch_size):
        vectors.extend(embedder.embed(texts[i : i + batch_size]))
    return vectors


def embedding_text(chunk: Chunk, *, context_prefix: bool = False) -> str:
    """The text that is embedded. With `context_prefix` it starts with "company | document |
    section", so a chunk of a bare table or a short paragraph still says where it comes from. The
    stored chunk text (quotes, the citation guard, BM25, the reranker) is not changed."""
    if not context_prefix:
        return chunk.text
    return f"{chunk.company} | {chunk.doc_id} | {chunk.section or ''}\n{chunk.text}"


def _index(
    store: VectorStore,
    embedder: Embedder,
    doc_id: str,
    chunks: list[Chunk],
    batch_size: int,
    context_prefix: bool = False,
) -> None:
    """Replace the chunks of a document: nothing is duplicated and no stale chunk stays."""
    texts = [embedding_text(c, context_prefix=context_prefix) for c in chunks]
    embeddings = embed_in_batches(embedder, texts, batch_size)
    store.delete_document(doc_id)
    store.upsert(chunks, embeddings)


def ingest_html_text(
    html: str,
    *,
    doc_id: str,
    ticker: str,
    form: str,
    store: VectorStore,
    embedder: Embedder,
    size: int,
    overlap: int,
    batch_size: int,
    expected_year: int | None = None,
    table_headers: bool = False,
    context_prefix: bool = False,
) -> IngestResult:
    """Index one EDGAR filing given as HTML text. `expected_year`, when given, must equal the
    fiscal year the filing declares (dei:DocumentFiscalYearFocus)."""
    filing = parse_10k_html(html)
    if expected_year is not None and filing.fiscal_year != expected_year:
        raise ValueError(
            f"fiscal_year is {expected_year}, but the filing says {filing.fiscal_year}"
        )
    company = company_for(ticker)
    chunks = chunk_filing(
        filing,
        company=company,
        ticker=ticker.upper(),
        doc_id=doc_id,
        doc_type="10-K" if form.upper() == "10-K" else "10-Q",
        size=size,
        overlap=overlap,
        table_headers=table_headers,
    )
    _index(store, embedder, doc_id, chunks, batch_size, context_prefix)
    return IngestResult(doc_id, company, len(chunks))


def ingest_pdf_file(
    path: Path,
    *,
    doc_id: str,
    ticker: str,
    fiscal_year: int,
    store: VectorStore,
    embedder: Embedder,
    size: int,
    overlap: int,
    batch_size: int,
    max_pages: int,
) -> IngestResult:
    """Index an uploaded PDF; `doc_id` is its (sanitised) file name."""
    company = company_for(ticker)
    chunks = chunk_pdf(
        parse_pdf(path, max_pages=max_pages),
        company=company,
        ticker=ticker.upper(),
        doc_id=doc_id,
        year=fiscal_year,
        size=size,
        overlap=overlap,
    )
    _index(store, embedder, doc_id, chunks, batch_size)
    return IngestResult(doc_id, company, len(chunks))


def ingest_html_file(
    path: Path,
    *,
    store: VectorStore,
    embedder: Embedder,
    size: int,
    overlap: int,
    batch_size: int,
    table_headers: bool = False,
    context_prefix: bool = False,
) -> IngestResult:
    """Index one EDGAR filing named like `aapl_10-K_2025.html`."""
    match = _DOC_STEM.match(path.stem)
    if not match:
        raise ValueError(f"{path.name}: expected a name like aapl_10-K_2025.html")
    return ingest_html_text(
        path.read_text(encoding="utf-8"),
        doc_id=path.stem,
        ticker=match["ticker"],
        form=match["form"],
        store=store,
        embedder=embedder,
        size=size,
        overlap=overlap,
        batch_size=batch_size,
        table_headers=table_headers,
        context_prefix=context_prefix,
    )


def register_results(manifest: Manifest, results: Sequence[IngestResult]) -> None:
    """Record ingested documents in the manifest. Each affected company's `index_version` is
    bumped once, which invalidates its BM25 index and answer caches."""
    for company in sorted({r.company for r in results}):
        entry = manifest.companies.setdefault(company, CompanyEntry())
        entry.index_version += 1
        entry.doc_ids = sorted(
            set(entry.doc_ids) | {r.doc_id for r in results if r.company == company}
        )


def ingest_folder(
    folder: Path,
    *,
    store: VectorStore,
    embedder: Embedder,
    manifest: Manifest,
    batch_size: int,
    table_headers: bool = False,
    context_prefix: bool = False,
) -> list[IngestResult]:
    """Ingest every *.html in the folder and record it in the manifest."""
    results = [
        ingest_html_file(
            path,
            store=store,
            embedder=embedder,
            size=manifest.chunk_size,
            overlap=manifest.chunk_overlap,
            batch_size=batch_size,
            table_headers=table_headers,
            context_prefix=context_prefix,
        )
        for path in sorted(folder.glob("*.html"))
    ]
    register_results(manifest, results)
    return results
