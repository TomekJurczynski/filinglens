"""Blue-green reindex (docs/03, chapter 10): build beside, check, switch, then drop the old."""

from collections.abc import Sequence
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from filinglens.api.deps import Deps
from filinglens.api.main import create_app
from filinglens.config import Settings
from filinglens.evals.dataset import QARecord
from filinglens.evals.runner import quick_hit_rate
from filinglens.ingestion.manifest import Manifest, manifest_path, read_manifest
from filinglens.ingestion.reindex import ReindexError, reindex
from filinglens.retrieval.vector_store import ChromaVectorStore, list_collections
from tests.fakes import FakeReranker, HashingEmbedder
from tests.integration.test_api import FIXTURE, client, make_settings

EMBEDDER = HashingEmbedder()


def raw_folder(tmp_path: Path, *tickers: str) -> Path:
    raw = tmp_path / "raw"
    raw.mkdir(exist_ok=True)
    for ticker in tickers:
        text = FIXTURE.read_text(encoding="utf-8")
        (raw / f"{ticker}_10-K_2026.html").write_text(text, encoding="utf-8")
    return raw


def run(settings: Settings, raw: Path, **kwargs: object):  # type: ignore[no-untyped-def]
    kwargs.setdefault("embedder", EMBEDDER)
    return reindex(settings, raw, **kwargs)  # type: ignore[arg-type]


def current(settings: Settings) -> Manifest:
    manifest = read_manifest(manifest_path(settings.data_dir))
    assert manifest is not None
    return manifest


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    built = make_settings(tmp_path)
    run(built, raw_folder(tmp_path, "mini", "other"))
    return built


def test_a_settings_change_is_503_until_reindex_fixes_it(
    settings: Settings, tmp_path: Path
) -> None:
    changed = settings.model_copy(update={"chunk_size": 400, "chunk_overlap": 40})
    response = client(changed).get("/ready")
    assert response.status_code == 503 and "make reindex" in response.json()["error"]["message"]
    old = current(settings)

    result = run(changed, tmp_path / "raw")

    new = current(changed)
    assert client(changed).get("/ready").status_code == 200
    assert new.collection == result.collection != old.collection
    assert new.chunk_size == 400 and result.documents == 2 and result.chunks > 0
    assert list_collections(settings.chroma_dir) == [new.collection]  # the old one is gone
    assert new.companies["mini"].index_version > old.companies["mini"].index_version


def test_a_document_without_a_source_file_stops_the_reindex(
    settings: Settings, tmp_path: Path
) -> None:
    (tmp_path / "raw" / "other_10-K_2026.html").unlink()  # e.g. it was uploaded through the API
    before = current(settings)
    with pytest.raises(ReindexError, match="other_10-K_2026"):
        run(settings, tmp_path / "raw")
    assert current(settings) == before and list_collections(settings.chroma_dir) == [
        before.collection
    ]
    run(settings, tmp_path / "raw", allow_missing=True)
    assert set(current(settings).companies) == {"mini"}


def test_a_failed_check_keeps_the_old_index(settings: Settings, tmp_path: Path) -> None:
    before = current(settings)
    with pytest.raises(ReindexError, match=r"Hit@5 0.20"):
        run(settings, tmp_path / "raw", check=lambda store, manifest: 0.2)
    assert current(settings) == before
    assert list_collections(settings.chroma_dir) == [before.collection]


class Interrupted(HashingEmbedder):
    calls = 0

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls += 1
        if self.calls > 1:
            raise KeyboardInterrupt
        return super().embed(texts)


def test_an_interrupted_run_leaves_the_working_index_and_the_next_one_cleans_up(
    settings: Settings, tmp_path: Path
) -> None:
    before = current(settings)
    chunks = ChromaVectorStore(settings.chroma_dir, before.collection).count()
    with pytest.raises(KeyboardInterrupt):
        run(settings, tmp_path / "raw", embedder=Interrupted())
    assert current(settings) == before
    assert ChromaVectorStore(settings.chroma_dir, before.collection).count() == chunks
    assert client(settings).get("/ready").status_code == 200

    run(settings, tmp_path / "raw")
    assert list_collections(settings.chroma_dir) == [current(settings).collection]


def test_keep_old_leaves_the_previous_collection(settings: Settings, tmp_path: Path) -> None:
    old = current(settings).collection
    run(settings, tmp_path / "raw", keep_old=True)
    assert set(list_collections(settings.chroma_dir)) == {old, current(settings).collection}


def test_a_running_api_follows_the_manifest_to_the_new_collection(
    settings: Settings, tmp_path: Path
) -> None:
    deps = Deps(settings, embedder_factory=lambda: EMBEDDER, reranker_factory=FakeReranker)
    first = deps.store(current(settings))
    run(settings, tmp_path / "raw")
    second = deps.store(current(settings))
    assert second is not first and second.count() > 0


def test_an_empty_source_folder_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(ReindexError, match="No filings"):
        run(make_settings(tmp_path), raw_folder(tmp_path))


# --- /ready says what is missing ------------------------------------------------------------------


def test_health_works_and_ready_explains_a_missing_index(tmp_path: Path) -> None:
    app = client(make_settings(tmp_path))
    assert app.get("/health").status_code == 200
    response = app.get("/ready")
    assert response.status_code == 503 and "ingest" in response.json()["error"]["message"]


def test_ready_notices_an_empty_collection(settings: Settings) -> None:
    store = ChromaVectorStore(settings.chroma_dir, current(settings).collection)
    store.delete_document("mini_10-K_2026")
    message = client(settings).get("/ready").json()["error"]["message"]
    assert "mini" in message and "no chunks" in message


class Broken(HashingEmbedder):
    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        raise OSError("model files are missing")


def test_models_are_loaded_at_startup_and_a_failure_shows_in_ready(settings: Settings) -> None:
    loaded: list[str] = []

    class Loads(HashingEmbedder):
        def embed(self, texts: Sequence[str]) -> list[list[float]]:
            loaded.append("embedder")
            return super().embed(texts)

    for embedder, status in [(Loads(), 200), (Broken(), 503)]:
        deps = Deps(settings, embedder_factory=lambda e=embedder: e, reranker_factory=FakeReranker)
        with TestClient(create_app(deps)) as app:
            assert app.get("/health").status_code == 200
            response = app.get("/ready")
        assert response.status_code == status
    assert loaded == ["embedder"]
    assert "model files are missing" in response.json()["error"]["message"]


def test_the_quick_check_reads_only_dev_questions_of_indexed_documents(settings: Settings) -> None:
    manifest = current(settings)
    deps = Deps(settings, embedder_factory=lambda: EMBEDDER, reranker_factory=FakeReranker)
    store, retriever = deps.store(manifest), deps.retriever(manifest)

    def record(number: int, **extra: object) -> QARecord:
        quote = "Cybersecurity incidents could disrupt operations."
        values: dict[str, object] = {
            "id": f"q{number:03d}",
            "companies": ["mini"],
            "category": "factual",
            "question": "Could cybersecurity incidents disrupt operations?",
            "reference_answer": "Yes.",
            "gold_evidence": [{"doc_id": "mini_10-K_2026", "section": "Item 1A", "quote": quote}],
            "answerable": True,
            "difficulty": "easy",
            **extra,
        }
        return QARecord.model_validate(values)

    indexed = {"mini_10-K_2026"}
    assert quick_hit_rate([record(1)], retriever, store, indexed, mode="hybrid") == 1.0
    skipped = [record(2, split="test")]
    assert quick_hit_rate(skipped, retriever, store, indexed, mode="hybrid") is None
    assert quick_hit_rate([record(3)], retriever, store, set(), mode="hybrid") is None
