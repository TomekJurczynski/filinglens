import pytest

SETTINGS_ENV_PREFIXES = (
    "APP_ENV", "LOG_LEVEL", "SEC_", "CHUNK_", "RETRIEVAL_MODE", "MIN_RELEVANCE_SCORE",
    "API_KEY", "LLM_", "JUDGE_MODEL", "LANGFUSE_",
)  # fmt: skip


@pytest.fixture(autouse=True)
def clean_settings_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the developer's real environment out of every test."""
    import os

    for name in list(os.environ):
        if name.startswith(SETTINGS_ENV_PREFIXES):
            monkeypatch.delenv(name)
