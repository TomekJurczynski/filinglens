"""Thin layer over LiteLLM: retries, timeout, cost and validated JSON output.

The rest of the code depends on the `LLMClient` protocol (core/interfaces.py), never on LiteLLM.
"""

import json
import re
from collections.abc import Callable, Sequence
from typing import Any

import litellm
from litellm.exceptions import (
    APIConnectionError,
    AuthenticationError,
    BadRequestError,
    InternalServerError,
    PermissionDeniedError,
    RateLimitError,
    ServiceUnavailableError,
    Timeout,
)
from pydantic import ValidationError
from tenacity import (
    RetryError,
    Retrying,
    retry_if_exception_type,
    wait_exponential_jitter,
)
from tenacity.wait import wait_base

from filinglens.config import Settings, cost_usd
from filinglens.core.interfaces import LLMResponse, Message, T

# Errors worth retrying: the provider is slow or overloaded, not the request is wrong.
RETRYABLE: tuple[type[Exception], ...] = (
    Timeout,
    RateLimitError,
    ServiceUnavailableError,
    InternalServerError,
    APIConnectionError,
)
ACCOUNT_WORDS = ("credit balance", "billing", "insufficient_quota", "quota exceeded")
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)
# Groq and others say how long to wait: "Please try again in 21.87s" or "in 1m5.2s" or "in 350ms"
_RETRY_HINT = re.compile(r"try again in (?:(\d+)m(?!s))?(?:(\d+(?:\.\d+)?)(ms|s))?", re.IGNORECASE)
RATE_LIMIT_ATTEMPTS = 8  # per-minute token limits need patience, other errors do not
MAX_HINTED_WAIT_S = 75.0


def retry_after_seconds(message: str) -> float | None:
    """The wait a provider asks for in a rate-limit message, or None when it names none."""
    found = _RETRY_HINT.search(message)
    if not found or not (found.group(1) or found.group(2)):
        return None
    minutes = float(found.group(1) or 0)
    amount = float(found.group(2) or 0)
    return minutes * 60 + (amount / 1000 if found.group(3) == "ms" else amount)


class HintedWait(wait_base):
    """Waits as long as the provider asks (plus a second) after a rate limit, else backs off."""

    def __init__(self, fallback: wait_base) -> None:
        self._fallback = fallback

    def __call__(self, retry_state: Any) -> float:
        error = retry_state.outcome.exception() if retry_state.outcome else None
        hint = retry_after_seconds(str(error)) if isinstance(error, RateLimitError) else None
        if hint is None:
            return float(self._fallback(retry_state))
        return min(hint + 1.0, MAX_HINTED_WAIT_S)


class LLMUnavailableError(RuntimeError):
    """The provider did not answer after the retries (API code `llm_unavailable`)."""


class BudgetExceededError(RuntimeError):
    """The hard cost cap of this client was reached; no further call is made."""


class LLMAccountError(RuntimeError):
    """The provider refuses the account: no credit left, or the key is not accepted. Retrying
    cannot help, so callers stop at once and keep what they have."""


class LLMInvalidOutputError(RuntimeError):
    """The model returned invalid JSON twice (API code `llm_invalid_output`)."""


def _as_dicts(messages: Sequence[Message]) -> list[dict[str, str]]:
    return [{"role": m.role, "content": m.content} for m in messages]


def parse_json_object(text: str, schema: type[T]) -> T:
    """Validate model output against the schema; tolerates a Markdown code fence."""
    return schema.model_validate(json.loads(_FENCE.sub("", text.strip())))


def _api_keys(settings: Settings) -> dict[str, str]:
    """Keys come from Settings (the only reader of .env) and are passed to LiteLLM explicitly."""
    keys = {"groq": settings.groq_api_key, "anthropic": settings.anthropic_api_key}
    return {provider: key for provider, key in keys.items() if key}


class LiteLLMClient:
    def __init__(
        self,
        model: str,
        *,
        fallback_model: str = "",
        temperature: float | None = 0.0,
        seed: int | None = None,
        reasoning_effort: str = "",
        max_output_tokens: int | None = None,
        max_cost_usd: float | None = None,
        api_keys: dict[str, str] | None = None,
        timeout_s: float = 60,
        max_retries: int = 3,
        rate_limit_attempts: int = RATE_LIMIT_ATTEMPTS,
        completion: Callable[..., Any] = litellm.completion,
        cost_of: Callable[[str, int, int], float] = cost_usd,
        wait: wait_base | None = None,
    ) -> None:
        self.model = model
        self.fallback_model = fallback_model
        self.temperature = temperature  # None: not sent (some models accept only the default)
        self.seed = seed  # None: not sent
        self.reasoning_effort = reasoning_effort  # "": not sent ("low", "medium", "high")
        self.max_output_tokens = max_output_tokens
        self.max_cost_usd = max_cost_usd  # hard cap on total_cost_usd; None = no cap
        self.api_keys = api_keys or {}  # provider prefix ("groq") -> key; never logged
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self.rate_limit_attempts = rate_limit_attempts
        self._completion = completion
        self._cost_of = cost_of
        self._wait = (
            wait if wait is not None else HintedWait(wait_exponential_jitter(initial=1, max=20))
        )
        self.total_cost_usd = 0.0

    @classmethod
    def from_settings(
        cls, settings: Settings, *, max_cost_usd: float | None = None
    ) -> "LiteLLMClient":
        return cls(
            settings.llm_model,
            fallback_model=settings.llm_fallback_model,
            temperature=settings.llm_temperature,
            seed=settings.llm_seed,
            reasoning_effort=settings.llm_reasoning_effort,
            max_output_tokens=settings.llm_max_output_tokens,
            max_cost_usd=max_cost_usd,
            api_keys=_api_keys(settings),
            timeout_s=settings.llm_timeout_s,
            max_retries=settings.llm_max_retries,
        )

    @classmethod
    def judge_from_settings(
        cls, settings: Settings, *, max_cost_usd: float | None = None, model: str = ""
    ) -> "LiteLLMClient":
        """Client for the judge model. Temperature is not sent: Claude Sonnet 5.5 rejects any
        non-default value with a 400. No fallback, so a run is never mixed across judges."""
        return cls(
            model or settings.judge_model,
            temperature=None,
            max_output_tokens=settings.llm_max_output_tokens,
            max_cost_usd=max_cost_usd,
            api_keys=_api_keys(settings),
            timeout_s=settings.llm_timeout_s,
            max_retries=settings.llm_max_retries,
        )

    def _check_budget(self) -> None:
        if self.max_cost_usd is not None and self.total_cost_usd >= self.max_cost_usd:
            raise BudgetExceededError(
                f"Cost cap reached: ${self.total_cost_usd:.4f} of ${self.max_cost_usd:.2f}"
            )

    # --- plain completion ---------------------------------------------------------------

    def _stop(self, retry_state: Any) -> bool:
        error = retry_state.outcome.exception() if retry_state.outcome else None
        limit = self.rate_limit_attempts if isinstance(error, RateLimitError) else self.max_retries
        return bool(retry_state.attempt_number >= limit)

    def _call(self, model: str, messages: Sequence[Message]) -> Any:
        self._check_budget()
        options: dict[str, Any] = {}
        if self.temperature is not None:
            options["temperature"] = self.temperature
        if self.seed is not None:
            options["seed"] = self.seed
        if self.reasoning_effort:
            options["reasoning_effort"] = self.reasoning_effort
        if self.max_output_tokens is not None:
            options["max_tokens"] = self.max_output_tokens
        key = self.api_keys.get(model.split("/")[0])
        if key:
            options["api_key"] = key
        retrying = Retrying(
            retry=retry_if_exception_type(RETRYABLE),
            stop=self._stop,
            wait=self._wait,
            reraise=False,
        )
        try:
            return retrying(
                self._completion,
                model=model,
                messages=_as_dicts(messages),
                timeout=self.timeout_s,
                **options,
            )
        except (AuthenticationError, PermissionDeniedError) as error:
            raise LLMAccountError(f"the provider does not accept the key: {error}") from error
        except BadRequestError as error:
            if any(word in str(error).lower() for word in ACCOUNT_WORDS):
                raise LLMAccountError(f"no credit or no access: {error}") from error
            raise

    def complete(self, messages: Sequence[Message], *, model: str | None = None) -> LLMResponse:
        chosen = model or self.model
        try:
            try:
                raw = self._call(chosen, messages)
            except RetryError:
                if not self.fallback_model or chosen == self.fallback_model:
                    raise
                chosen = self.fallback_model  # main provider is down: try the backup once
                raw = self._call(chosen, messages)
        except RetryError as error:
            raise LLMUnavailableError(
                f"LLM provider did not answer after {self.max_retries} attempts"
            ) from error
        usage = getattr(raw, "usage", None)
        prompt_tokens = getattr(usage, "prompt_tokens", 0) or 0
        completion_tokens = getattr(usage, "completion_tokens", 0) or 0
        cost = float(self._cost_of(chosen, prompt_tokens, completion_tokens))
        self.total_cost_usd += cost
        return LLMResponse(
            text=raw.choices[0].message.content or "",
            model=chosen,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_usd=cost,
        )

    # --- structured output --------------------------------------------------------------

    def complete_structured(
        self, messages: Sequence[Message], schema: type[T], *, model: str | None = None
    ) -> tuple[T, LLMResponse]:
        """Return a validated `schema` object. One retry that shows the model its validation
        error; a second failure raises LLMInvalidOutputError. Cost of both calls is summed."""
        instruction = Message(
            role="system",
            content=(
                "Answer with one JSON object only, no prose and no code fence, that matches "
                f"this JSON Schema:\n{json.dumps(schema.model_json_schema())}"
            ),
        )
        conversation = [instruction, *messages]
        first = self.complete(conversation, model=model)
        try:
            return parse_json_object(first.text, schema), first
        except (ValidationError, ValueError) as error:
            problem = str(error)
        retry_messages = [
            *conversation,
            Message(role="assistant", content=first.text),
            Message(
                role="user",
                content=f"Your answer was not valid: {problem}\nReturn corrected JSON only.",
            ),
        ]
        second = self.complete(retry_messages, model=model)
        second = second.model_copy(
            update={
                "prompt_tokens": first.prompt_tokens + second.prompt_tokens,
                "completion_tokens": first.completion_tokens + second.completion_tokens,
                "cost_usd": first.cost_usd + second.cost_usd,
            }
        )
        try:
            return parse_json_object(second.text, schema), second
        except (ValidationError, ValueError) as error:
            raise LLMInvalidOutputError(f"Model returned invalid JSON twice: {error}") from error
