"""Command line interface: `filinglens ingest <folder>`."""

from pathlib import Path
from typing import Annotated

import typer

from filinglens.config import ConfigError, Settings, load_settings
from filinglens.ingestion.embeddings import SentenceTransformerEmbedder
from filinglens.ingestion.manifest import (
    Manifest,
    manifest_path,
    new_manifest,
    read_manifest,
    write_manifest,
)
from filinglens.ingestion.pipeline import ingest_folder
from filinglens.retrieval.vector_store import ChromaVectorStore

app = typer.Typer(help="FilingLens command line tools.", no_args_is_help=True)


def _settings() -> Settings:
    try:
        return load_settings()
    except ConfigError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(code=2) from None


def _manifest_for(settings: Settings) -> tuple[Manifest, Path]:
    path = manifest_path(settings.data_dir)
    existing = read_manifest(path)
    if existing is None:
        return (
            new_manifest(
                settings.embed_model,
                settings.embed_model_revision,
                settings.chunk_size,
                settings.chunk_overlap,
                settings.index_schema_version,
            ),
            path,
        )
    problem = existing.mismatch(
        settings.embed_model,
        settings.embed_model_revision,
        settings.chunk_size,
        settings.chunk_overlap,
        settings.index_schema_version,
    )
    if problem:
        typer.echo(problem, err=True)
        raise typer.Exit(code=3)
    return existing, path


@app.callback()
def main() -> None:
    """FilingLens command line tools."""


@app.command()
def ingest(
    folder: Annotated[
        Path, typer.Argument(help="Folder with filings named like aapl_10-K_2025.html")
    ] = Path("data/raw"),
) -> None:
    """Index the filings of a folder into the vector store."""
    settings = _settings()
    manifest, path = _manifest_for(settings)
    store = ChromaVectorStore(settings.chroma_dir, manifest.collection)
    embedder = SentenceTransformerEmbedder(
        settings.embed_model, settings.embed_model_revision, settings.embed_batch_size
    )
    results = ingest_folder(
        folder,
        store=store,
        embedder=embedder,
        manifest=manifest,
        batch_size=settings.embed_batch_size,
    )
    write_manifest(path, manifest)
    for r in results:
        typer.echo(f"{r.doc_id}: {r.chunks} chunks")
    typer.echo(f"{len(results)} documents, {store.count()} chunks in {manifest.collection}")


if __name__ == "__main__":
    app()
