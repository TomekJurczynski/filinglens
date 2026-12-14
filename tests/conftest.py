from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

PRODUCTION_DATA = Path(__file__).resolve().parents[1] / "data"

SETTINGS_ENV_PREFIXES = (
    "APP_ENV", "LOG_LEVEL", "SEC_", "CHUNK_", "RETRIEVAL_MODE", "MIN_RELEVANCE_SCORE",
    "API_KEY", "LLM_", "JUDGE_MODEL", "LANGFUSE_", "DATA_DIR", "CHROMA_DIR", "FACTS_DB",
    "EDGAR_CACHE_DIR", "TRACE_DIR",
)  # fmt: skip


@pytest.fixture(autouse=True)
def clean_settings_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the developer's real environment out of every test."""
    import os

    for name in list(os.environ):
        if name.startswith(SETTINGS_ENV_PREFIXES):
            monkeypatch.delenv(name)


@pytest.fixture(autouse=True)
def no_production_index(monkeypatch: pytest.MonkeyPatch) -> None:
    """Opening a Chroma directory under data/ fails: even reading it rewrites its files."""
    from filinglens.retrieval import vector_store

    real = vector_store._client

    def guarded(path: Path | str) -> Any:
        if Path(path).resolve().is_relative_to(PRODUCTION_DATA):
            raise AssertionError(f"a test tried to open production data: {path}")
        return real(path)

    monkeypatch.setattr(vector_store, "_client", guarded)


def _fingerprint() -> dict[str, tuple[int, int]]:
    """Size and modification time of every file of data/ (empty when there is no data)."""
    return {
        str(p.relative_to(PRODUCTION_DATA)): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in PRODUCTION_DATA.rglob("*")
        if p.is_file()
    }


@pytest.fixture(scope="session", autouse=True)
def production_data_unchanged() -> Iterator[None]:
    """The second net, for every other writer (facts database, manifest, traces, cache)."""
    before = _fingerprint()
    yield
    after = _fingerprint()
    changed = sorted(
        name for name in before.keys() | after.keys() if before.get(name) != after.get(name)
    )
    assert not changed, (
        f"the tests changed production data: {changed[:5]} "
        "(or something else wrote to data/ while they ran)"
    )
