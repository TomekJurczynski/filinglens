"""Index manifest: which model and chunking settings built the index (docs/03, chapter 10)."""

import re
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, Field


class CompanyEntry(BaseModel):
    index_version: int = 0  # bumped by every ingestion of this company
    doc_ids: list[str] = Field(default_factory=list)


class Manifest(BaseModel):
    embed_model: str
    embed_revision: str = ""
    chunk_size: int
    chunk_overlap: int
    index_schema_version: int
    collection: str
    created_at: str
    companies: dict[str, CompanyEntry] = Field(default_factory=dict)

    def mismatch(
        self, embed_model: str, revision: str, chunk_size: int, chunk_overlap: int, schema: int
    ) -> str | None:
        """Describe how the index differs from the current settings, or None when it matches."""
        built = (
            self.embed_model,
            self.embed_revision,
            self.chunk_size,
            self.chunk_overlap,
            self.index_schema_version,
        )
        wanted = (embed_model, revision, chunk_size, chunk_overlap, schema)
        if built == wanted:
            return None
        return f"Index built with {built}, settings use {wanted}. Run `make reindex`."


def collection_name(embed_model: str, schema_version: int) -> str:
    """e.g. filings__bge-small-en-v1-5__v1"""
    slug = re.sub(r"[^a-z0-9]+", "-", embed_model.split("/")[-1].lower()).strip("-")
    return f"filings__{slug}__v{schema_version}"


def manifest_path(data_dir: Path) -> Path:
    return data_dir / "index" / "manifest.json"


def read_manifest(path: Path) -> Manifest | None:
    return Manifest.model_validate_json(path.read_text(encoding="utf-8")) if path.exists() else None


def write_manifest(path: Path, manifest: Manifest) -> None:
    """Write atomically: a reader (the API) never sees a half-written manifest."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(manifest.model_dump_json(indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def new_manifest(
    embed_model: str, revision: str, chunk_size: int, chunk_overlap: int, schema: int
) -> Manifest:
    return Manifest(
        embed_model=embed_model,
        embed_revision=revision,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        index_schema_version=schema,
        collection=collection_name(embed_model, schema),
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
    )
