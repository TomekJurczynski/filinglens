from pathlib import Path

import pytest

from filinglens.config import ConfigError, Settings, load_settings

UA = "Test Person test@example.com"
ROOT = Path(__file__).resolve().parents[2]


def make(**overrides: object) -> Settings:
    values: dict[str, object] = {"sec_user_agent": UA, **overrides}
    return Settings(_env_file=None, **values)  # type: ignore[arg-type]


def test_defaults_match_the_env_example() -> None:
    s = make()
    assert s.app_env == "local"
    assert (s.chunk_size, s.chunk_overlap) == (900, 120)
    assert s.retrieval_mode == "hybrid_rerank"
    assert s.min_relevance_score == 0.63
    assert s.rrf_k == 60
    assert s.rerank_model_revision == "233902d25c440f23af6f7d6e94d2946bac0bee0a"


def test_missing_sec_user_agent_stops_startup_with_a_readable_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(ROOT / "tests")  # no .env here
    with pytest.raises(ConfigError) as error:
        load_settings(env_file=None)
    message = str(error.value)
    assert "SEC_USER_AGENT" in message
    assert "Traceback" not in message


@pytest.mark.parametrize("value", ["Name Surname", "Name Surname é@example.com"])
def test_sec_user_agent_needs_an_email_in_ascii(value: str) -> None:
    with pytest.raises(ValueError, match="SEC_USER_AGENT"):
        make(sec_user_agent=value)


@pytest.mark.parametrize("overlap", [900, 1000])
def test_chunk_overlap_must_be_smaller_than_chunk_size(overlap: int) -> None:
    with pytest.raises(ValueError, match="CHUNK_OVERLAP"):
        make(chunk_size=900, chunk_overlap=overlap)


def test_sec_rate_limit_stays_below_the_sec_limit() -> None:
    with pytest.raises(ValueError, match="SEC_MAX_RPS"):
        make(sec_max_rps=11)


def test_prod_profile_requires_an_api_key() -> None:
    with pytest.raises(ValueError, match="API_KEY"):
        make(app_env="prod", api_key="")
    assert make(app_env="prod", api_key="secret").api_key == "secret"


def test_unknown_retrieval_mode_is_rejected() -> None:
    with pytest.raises(ValueError, match="retrieval_mode"):
        make(retrieval_mode="bm25_only")


def test_env_example_is_valid_once_the_user_agent_is_filled_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SEC_USER_AGENT", UA)
    settings = Settings(_env_file=ROOT / ".env.example")
    assert settings.chunk_overlap < settings.chunk_size


def test_a_value_that_is_only_a_comment_counts_as_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    # `docker compose` reads "API_KEY=      # empty = no auth" from env_file as the value
    # "# empty = no auth"; python-dotenv reads it as "". Both must mean the same.
    monkeypatch.setenv("API_KEY", "# empty = no authorization")
    monkeypatch.setenv("LLM_FALLBACK_MODEL", "  # optional")
    monkeypatch.setenv("LLM_SEED", "# optional: an integer")
    s = make()
    assert (s.api_key, s.llm_fallback_model, s.llm_seed) == ("", "", None)


def test_storage_paths_follow_data_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    s = make()
    assert s.chroma_dir == tmp_path / "index" / "chroma"
    assert s.facts_db == tmp_path / "index" / "facts.sqlite"
    assert s.edgar_cache_dir == tmp_path / "cache" / "edgar"


def test_a_storage_path_that_is_set_wins_over_data_dir(tmp_path: Path) -> None:
    s = make(data_dir=tmp_path, chroma_dir=tmp_path / "elsewhere")
    assert s.chroma_dir == tmp_path / "elsewhere"
    assert s.facts_db == tmp_path / "index" / "facts.sqlite"


def test_the_default_storage_paths_are_unchanged() -> None:
    s = make()
    assert s.chroma_dir == Path("./data/index/chroma")
    assert s.facts_db == Path("./data/index/facts.sqlite")
    assert s.edgar_cache_dir == Path("./data/cache/edgar")


def test_env_example_does_not_pin_the_storage_paths_away_from_data_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("SEC_USER_AGENT", UA)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    s = Settings(_env_file=ROOT / ".env.example")
    assert s.chroma_dir == tmp_path / "index" / "chroma"


def test_v1_1_defaults_and_the_rung_1_setting_can_be_restored() -> None:
    s = make()
    assert (s.rerank_blend, s.top_k_final) == (0.3, 8)
    rung1 = make(rerank_blend=0.0, top_k_final=6)
    assert (rung1.rerank_blend, rung1.top_k_final) == (0.0, 6)
