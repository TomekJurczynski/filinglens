"""The guard of tests/conftest.py: no test may open the production index."""

from pathlib import Path

import pytest

from filinglens.retrieval import vector_store

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("path", ["data/index/chroma", "data", "data/index/other"])
def test_opening_a_production_path_is_refused(path: str) -> None:
    with pytest.raises(AssertionError, match="production data"):
        vector_store.ChromaVectorStore(ROOT / path, "filings__guard__v1")


def test_a_temporary_path_works(tmp_path: Path) -> None:
    vector_store.ChromaVectorStore(tmp_path / "chroma", "filings__guard__v1")
