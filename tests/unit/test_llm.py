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
    kwargs.setdefault("rate_limit_attempts", kwargs.get("max_retries", 3))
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


def test_temperature_is_omitted_for_a_judge_that_rejects_it() -> None:
    llm, fake = client(["ok"], temperature=None, max_output_tokens=100)
    llm.complete(USER)
    assert "temperature" not in fake.calls[0]
    assert fake.calls[0]["max_tokens"] == 100


def test_temperature_and_max_tokens_are_sent_by_default() -> None:
    llm, fake = client(["ok"])
    llm.complete(USER)
    assert fake.calls[0]["temperature"] == 0.0
    assert "max_tokens" not in fake.calls[0]


def test_cost_cap_stops_the_next_call() -> None:
    from filinglens.core.llm import BudgetExceededError

    llm, fake = client(["a", "b", "c"], max_cost_usd=0.002)  # each call costs 0.001
    llm.complete(USER)
    llm.complete(USER)
    with pytest.raises(BudgetExceededError, match="Cost cap"):
        llm.complete(USER)
    assert len(fake.calls) == 2  # the third call was never made


def test_cost_comes_from_tokens_and_our_price_table() -> None:
    from filinglens.config import UnknownModelPriceError, cost_usd

    # 1M input at 2.00 + 1M output at 10.00
    assert cost_usd("anthropic/claude-sonnet-5-5", 1_000_000, 1_000_000) == pytest.approx(12.0)
    assert cost_usd("groq/openai/gpt-oss-120b", 3000, 1500) == pytest.approx(0.002055)
    with pytest.raises(UnknownModelPriceError):
        cost_usd("groq/unknown", 1, 1)


def test_default_cost_function_ignores_litellm() -> None:
    fake = FakeCompletion(["x"])
    llm = LiteLLMClient("groq/openai/gpt-oss-120b", completion=fake, wait=wait_none())
    response = llm.complete(USER)  # 10 prompt + 5 completion tokens
    assert response.cost_usd == pytest.approx((10 * 0.33 + 5 * 0.71) / 1_000_000)


def test_judge_client_has_no_fallback_and_no_temperature() -> None:
    from filinglens.config import Settings

    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        sec_user_agent="T T t@example.com",
        llm_model="groq/openai/gpt-oss-120b",
        llm_fallback_model="groq/openai/gpt-oss-20b",
        judge_model="anthropic/claude-sonnet-5-5",
    )
    judge = LiteLLMClient.judge_from_settings(settings, max_cost_usd=0.5)
    assert (judge.model, judge.fallback_model, judge.temperature) == (
        "anthropic/claude-sonnet-5-5",
        "",
        None,
    )
    assert judge.max_cost_usd == 0.5


def test_api_key_is_passed_explicitly_by_provider() -> None:
    llm, fake = client(["ok", "ok"], api_keys={"fake": "k-123"})
    llm.complete(USER)
    assert fake.calls[0]["api_key"] == "k-123"
    llm.api_keys = {}
    llm.complete(USER)
    assert "api_key" not in fake.calls[1]


def test_retry_hint_is_read_from_the_provider_message() -> None:
    from filinglens.core.llm import retry_after_seconds

    assert retry_after_seconds("Limit 8000. Please try again in 21.87s. Need more?") == 21.87
    assert retry_after_seconds("Please try again in 1m5.2s.") == pytest.approx(65.2)
    assert retry_after_seconds("Please try again in 350ms") == pytest.approx(0.35)
    assert retry_after_seconds("slow down") is None


def test_rate_limit_waits_as_long_as_the_provider_asks() -> None:
    from tenacity import RetryCallState

    from filinglens.core.llm import HintedWait

    waiter = HintedWait(wait_none())

    def state(error: Exception) -> RetryCallState:
        call = RetryCallState(retry_object=None, fn=None, args=(), kwargs={})  # type: ignore[arg-type]
        call.set_exception((type(error), error, None))  # type: ignore[arg-type]
        return call

    hinted = RateLimitError("Please try again in 10s", llm_provider="fake", model="fake/llm")
    assert waiter(state(hinted)) == 11.0
    assert waiter(state(rate_limit())) == 0  # no hint: the fallback backoff
    huge = RateLimitError("Please try again in 9m", llm_provider="fake", model="fake/llm")
    assert waiter(state(huge)) == 75.0  # never waits longer than the cap


def test_rate_limits_get_more_attempts_than_other_errors() -> None:
    llm, fake = client([rate_limit()] * 4 + ["finally"], max_retries=2, rate_limit_attempts=5)
    assert llm.complete(USER).text == "finally"
    assert len(fake.calls) == 5
