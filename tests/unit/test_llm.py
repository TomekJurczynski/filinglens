import pytest
from litellm.exceptions import BadRequestError, RateLimitError
from pydantic import BaseModel
from tenacity.wait import wait_none

from filinglens.core.interfaces import LLMClient, Message
from filinglens.core.llm import (
    LiteLLMClient,
    LLMInvalidOutputError,
    LLMUnavailableError,
    parse_json_object,
)
from tests.fakes import FakeCompletion, FakeLLM

USER = [Message(role="user", content="hi")]


class Verdict(BaseModel):
    label: str
    score: int


def rate_limit() -> RateLimitError:
    return RateLimitError("slow down", llm_provider="fake", model="fake/llm")


def client(script: list[str | Exception], **kwargs: object) -> tuple[LiteLLMClient, FakeCompletion]:
    fake = FakeCompletion(script)
    llm = LiteLLMClient(
        "fake/llm",
        completion=fake,
        cost_of=fake.cost_of,
        wait=wait_none(),
        **kwargs,  # type: ignore[arg-type]
    )
    return llm, fake


def test_complete_returns_text_tokens_and_cost() -> None:
    llm, fake = client(["hello"])
    response = llm.complete(USER)
    assert (response.text, response.prompt_tokens, response.completion_tokens) == ("hello", 10, 5)
    assert response.cost_usd == pytest.approx(0.001)
    assert llm.total_cost_usd == pytest.approx(0.001)
    assert fake.calls[0]["model"] == "fake/llm"
    assert fake.calls[0]["timeout"] == 60


def test_transient_errors_are_retried() -> None:
    llm, fake = client([rate_limit(), rate_limit(), "finally"], max_retries=3)
    assert llm.complete(USER).text == "finally"
    assert len(fake.calls) == 3


def test_gives_up_after_the_configured_attempts() -> None:
    llm, fake = client([rate_limit()] * 3, max_retries=3)
    with pytest.raises(LLMUnavailableError, match="3 attempts"):
        llm.complete(USER)
    assert len(fake.calls) == 3


def test_a_bad_request_is_not_retried() -> None:
    error = BadRequestError("nope", llm_provider="fake", model="fake/llm")
    llm, fake = client([error, "never reached"])
    with pytest.raises(BadRequestError):
        llm.complete(USER)
    assert len(fake.calls) == 1


def test_fallback_model_is_used_when_the_main_one_is_down() -> None:
    llm, fake = client([rate_limit(), rate_limit(), "from backup"], max_retries=2)
    llm.fallback_model = "fake/backup"
    response = llm.complete(USER)
    assert response.text == "from backup"
    assert response.model == "fake/backup"
    assert [c["model"] for c in fake.calls] == ["fake/llm", "fake/llm", "fake/backup"]


def test_structured_output_success() -> None:
    llm, fake = client(['{"label": "ok", "score": 3}'])
    verdict, response = llm.complete_structured(USER, Verdict)
    assert verdict == Verdict(label="ok", score=3)
    assert len(fake.calls) == 1
    system = fake.calls[0]["messages"][0]  # type: ignore[index]
    assert "JSON Schema" in system["content"] and "score" in system["content"]
    assert response.cost_usd == pytest.approx(0.001)


def test_code_fence_around_json_is_tolerated() -> None:
    assert parse_json_object('```json\n{"label": "a", "score": 1}\n```', Verdict).score == 1


def test_one_validation_retry_shows_the_model_its_error_and_sums_the_cost() -> None:
    llm, fake = client(['{"label": "ok", "score": "high"}', '{"label": "ok", "score": 7}'])
    verdict, response = llm.complete_structured(USER, Verdict)
    assert verdict.score == 7
    assert len(fake.calls) == 2
    retry_messages = fake.calls[1]["messages"]
    assert retry_messages[-2]["role"] == "assistant"  # type: ignore[index]
    assert "not valid" in retry_messages[-1]["content"]  # type: ignore[index]
    assert "score" in retry_messages[-1]["content"]  # type: ignore[index]
    assert response.cost_usd == pytest.approx(0.002)
    assert (response.prompt_tokens, response.completion_tokens) == (20, 10)


def test_two_invalid_answers_raise_invalid_output() -> None:
    llm, fake = client(["not json at all", '{"label": 1}'])
    with pytest.raises(LLMInvalidOutputError):
        llm.complete_structured(USER, Verdict)
    assert len(fake.calls) == 2  # exactly one retry, never more


def test_fake_llm_goes_through_the_real_code_paths() -> None:
    llm = FakeLLM([rate_limit(), '{"label": "x", "score": 1}'])
    assert isinstance(llm, LLMClient)
    verdict, _ = llm.complete_structured(USER, Verdict)
    assert verdict.label == "x"
    assert len(llm.calls) == 2


def test_from_settings_uses_the_configured_values() -> None:
    from filinglens.config import Settings

    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        sec_user_agent="T T t@example.com",
        llm_model="groq/some-model",
        llm_fallback_model="anthropic/other",
        llm_timeout_s=30,
        llm_max_retries=2,
    )
    llm = LiteLLMClient.from_settings(settings)
    assert (llm.model, llm.fallback_model, llm.timeout_s, llm.max_retries) == (
        "groq/some-model",
        "anthropic/other",
        30,
        2,
    )
