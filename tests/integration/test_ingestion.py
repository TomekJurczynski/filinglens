import json
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from filinglens import cli
from filinglens.ingestion.manifest import (
    collection_name,
    manifest_path,
    new_manifest,
    read_manifest,
    write_manifest,
)
from filinglens.ingestion.pipeline import company_for, ingest_folder, ingest_html_file
from filinglens.retrieval.vector_store import ChromaVectorStore
from tests.fakes import HashingEmbedder

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "mini_10k.html"
EMBEDDER = HashingEmbedder()
SIZE, OVERLAP = 900, 120


@pytest.fixture
def raw(tmp_path: Path) -> Path:
    folder = tmp_path / "raw"
    folder.mkdir()
    shutil.copy(FIXTURE, folder / "mini_10-K_2026.html")
    return folder


@pytest.fixture
def store(tmp_path: Path) -> ChromaVectorStore:
    return ChromaVectorStore(tmp_path / "chroma", "filings__test__v1")


def test_fixture_is_ingested_and_a_known_chunk_is_found(
    raw: Path, store: ChromaVectorStore
) -> None:
    result = ingest_html_file(
        raw / "mini_10-K_2026.html",
        store=store,
        embedder=EMBEDDER,
        size=SIZE,
        overlap=OVERLAP,
        batch_size=2,
    )
    assert result.doc_id == "mini_10-K_2026"
    assert result.chunks == store.count()
    hits = store.query(EMBEDDER.embed(["cybersecurity incidents could disrupt operations"])[0], 1)
    assert hits[0].chunk.section == "Item 1A"
    assert "Cybersecurity incidents could disrupt operations." in hits[0].chunk.text
    assert hits[0].chunk.source_label.startswith("mini_10-K_2026, Item 1A, para ")
    assert hits[0].chunk.year == 2026


def test_ingesting_twice_does_not_duplicate_chunks(raw: Path, store: ChromaVectorStore) -> None:
    kwargs = {
        "store": store,
        "embedder": EMBEDDER,
        "size": SIZE,
        "overlap": OVERLAP,
        "batch_size": 4,
    }
    first = ingest_html_file(raw / "mini_10-K_2026.html", **kwargs)  # type: ignore[arg-type]
    second = ingest_html_file(raw / "mini_10-K_2026.html", **kwargs)  # type: ignore[arg-type]
    assert first.chunks == second.chunks == store.count()


def test_file_names_must_follow_the_convention(tmp_path: Path, store: ChromaVectorStore) -> None:
    bad = tmp_path / "annual report.html"
    bad.write_text("<html></html>", encoding="utf-8")
    with pytest.raises(ValueError, match=r"aapl_10-K_2025\.html"):
        ingest_html_file(
            bad, store=store, embedder=EMBEDDER, size=SIZE, overlap=OVERLAP, batch_size=1
        )


def test_known_tickers_map_to_company_names() -> None:
    assert [company_for(t) for t in ("AAPL", "wmt", "COST", "XYZ")] == [
        "apple", "walmart", "costco", "xyz",
    ]  # fmt: skip


def test_folder_ingestion_updates_the_manifest(raw: Path, store: ChromaVectorStore) -> None:
    manifest = new_manifest("fake/model", "rev1", SIZE, OVERLAP, 1)
    ingest_folder(raw, store=store, embedder=EMBEDDER, manifest=manifest, batch_size=8)
    assert manifest.companies["mini"].index_version == 1
    assert manifest.companies["mini"].doc_ids == ["mini_10-K_2026"]
    ingest_folder(raw, store=store, embedder=EMBEDDER, manifest=manifest, batch_size=8)
    assert manifest.companies["mini"].index_version == 2
    assert manifest.companies["mini"].doc_ids == ["mini_10-K_2026"]


def test_manifest_roundtrip_and_mismatch_message(tmp_path: Path) -> None:
    manifest = new_manifest("BAAI/bge-small-en-v1.5", "abc123", 900, 120, 1)
    path = manifest_path(tmp_path)
    assert read_manifest(path) is None
    write_manifest(path, manifest)
    loaded = read_manifest(path)
    assert loaded == manifest
    assert loaded is not None
    assert loaded.collection == "filings__bge-small-en-v1-5__v1"
    assert loaded.mismatch("BAAI/bge-small-en-v1.5", "abc123", 900, 120, 1) is None
    message = loaded.mismatch("other/model", "abc123", 900, 120, 1)
    assert message is not None and "make reindex" in message
    assert loaded.mismatch("BAAI/bge-small-en-v1.5", "other-revision", 900, 120, 1)
    assert json.loads(path.read_text(encoding="utf-8"))["embed_model"] == "BAAI/bge-small-en-v1.5"


def test_collection_name_slug() -> None:
    assert collection_name("BAAI/bge-small-en-v1.5", 1) == "filings__bge-small-en-v1-5__v1"


def test_cli_ingest_writes_chunks_and_manifest(
    raw: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SEC_USER_AGENT", "Test Person test@example.com")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("CHROMA_DIR", str(tmp_path / "data" / "index" / "chroma"))
    monkeypatch.setattr(cli, "SentenceTransformerEmbedder", lambda *_a, **_k: EMBEDDER)
    monkeypatch.chdir(tmp_path)  # no .env here
    result = CliRunner().invoke(cli.app, ["ingest", str(raw)])
    assert result.exit_code == 0, result.output
    assert "mini_10-K_2026" in result.output
    assert read_manifest(manifest_path(tmp_path / "data")) is not None


def test_cli_refuses_an_index_built_with_other_settings(
    raw: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SEC_USER_AGENT", "Test Person test@example.com")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("CHROMA_DIR", str(tmp_path / "data" / "index" / "chroma"))
    monkeypatch.setattr(cli, "SentenceTransformerEmbedder", lambda *_a, **_k: EMBEDDER)
    monkeypatch.chdir(tmp_path)
    write_manifest(
        manifest_path(tmp_path / "data"), new_manifest("other/model", "rev1", 900, 120, 1)
    )
    result = CliRunner().invoke(cli.app, ["ingest", str(raw)])
    assert result.exit_code == 3
    assert "make reindex" in result.output
