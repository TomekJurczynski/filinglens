"""Blue-green reindex (docs/03, chapter 10).

The new index is built in its own collection beside the working one, from the filings in a
folder. Only when it is complete (and passes the quick retrieval check, if one is given) does the
manifest switch to it, atomically, and only then is the old collection dropped. A failure or an
interruption at any point leaves the working index as it was; a half-built collection of a killed
process is removed by the next run.

Documents that are in the index but have no file in the folder (uploaded or fetched through the
API, which does not keep the files) would silently disappear, so they stop the run unless
`allow_missing` is set.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from filinglens.config import Settings
from filinglens.core.interfaces import VectorStore
from filinglens.ingestion.embeddings import Embedder
from filinglens.ingestion.manifest import (
    Manifest,
    manifest_path,
    new_manifest,
    read_manifest,
    write_manifest,
)
from filinglens.ingestion.pipeline import ingest_folder
from filinglens.retrieval.vector_store import ChromaVectorStore, drop_collection, list_collections

# Marks the collections this module creates; only those are removed as leftovers.
_BUILD_MARK = "__r"

Check = Callable[[VectorStore, Manifest], float | None]


class ReindexError(Exception):
    """The reindex was refused or failed its check; the working index is unchanged."""


@dataclass(frozen=True)
class ReindexResult:
    collection: str
    documents: int
    chunks: int
    hit_at_5: float | None  # None: no check ran
    dropped: str | None  # the old collection, when it was removed


def reindex(
    settings: Settings,
    source: Path,
    *,
    embedder: Embedder,
    check: Check | None = None,
    min_hit: float = 0.5,
    allow_missing: bool = False,
    keep_old: bool = False,
) -> ReindexResult:
    files = sorted(source.glob("*.html"))
    if not files:
        raise ReindexError(f"No filings (*.html) in {source}.")
    path = manifest_path(settings.data_dir)
    old = read_manifest(path)
    if old is not None and not allow_missing:
        known = {f.stem for f in files}
        missing = sorted(d for e in old.companies.values() for d in e.doc_ids if d not in known)
        if missing:
            raise ReindexError(
                f"These indexed documents have no file in {source} and would be lost: "
                f"{', '.join(missing)}. Put the files there or pass --allow-missing."
            )
    for name in list_collections(settings.chroma_dir):
        if _BUILD_MARK in name and (old is None or name != old.collection):
            drop_collection(settings.chroma_dir, name)  # left by an earlier run

    new = new_manifest(
        settings.embed_model,
        settings.embed_model_revision,
        settings.chunk_size,
        settings.chunk_overlap,
        settings.index_schema_version,
    )
    new.collection += f"{_BUILD_MARK}{datetime.now(UTC):%Y%m%d%H%M%S%f}"
    store = ChromaVectorStore(settings.chroma_dir, new.collection)
    try:
        results = ingest_folder(
            source,
            store=store,
            embedder=embedder,
            manifest=new,
            batch_size=settings.embed_batch_size,
        )
        for company, entry in new.companies.items():
            if old is not None and company in old.companies:
                # Higher than before, so that caches keyed by the version are rebuilt.
                entry.index_version += old.companies[company].index_version
        hit = check(store, new) if check else None
        if hit is not None and hit < min_hit:
            raise ReindexError(
                f"The new index fails the quick check: Hit@5 {hit:.2f} is below {min_hit:.2f}. "
                "The old index stays."
            )
        chunks = store.count()
        write_manifest(path, new)  # the switch
    except BaseException:
        drop_collection(settings.chroma_dir, new.collection)
        raise
    dropped = None
    if old is not None and not keep_old:
        drop_collection(settings.chroma_dir, old.collection)
        dropped = old.collection
    return ReindexResult(new.collection, len(results), chunks, hit, dropped)
