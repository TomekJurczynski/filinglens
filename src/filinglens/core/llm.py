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
    InternalServerError,
    RateLimitError,
    ServiceUnavailableError,
    Timeout,
)
from pydantic import ValidationError
from tenacity import (
    RetryError,
    Retrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)
from tenacity.wait import wait_base

from filinglens.config import Settings
from filinglens.core.interfaces import LLMResponse, Message, T

# Errors worth retrying: the provider is slow or overloaded, not the request is wrong.
RETRYABLE: tuple[type[Exception], ...] = (
    Timeout,
    RateLimitError,
    ServiceUnavailableError,
    InternalServerError,
    APIConnectionError,
)
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


class LLMUnavailableError(RuntimeError):
    """The provider did not answer after the retries (API code `llm_unavailable`)."""


class LLMInvalidOutputError(RuntimeError):
    """The model returned invalid JSON twice (API code `llm_invalid_output`)."""


def _as_dicts(messages: Sequence[Message]) -> list[dict[str, str]]:
    return [{"role": m.role, "content": m.content} for m in messages]


def parse_json_object(text: str, schema: type[T]) -> T:
    """Validate model output against the schema; tolerates a Markdown code fence."""
    return schema.model_validate(json.loads(_FENCE.sub("", text.strip())))


class LiteLLMClient:
    def __init__(
        self,
        model: str,
        *,
        fallback_model: str = "",
        temperature: float = 0.0,
        timeout_s: float = 60,
        max_retries: int = 3,
        completion: Callable[..., Any] = litellm.completion,
        cost_of: Callable[[Any], float] = litellm.completion_cost,
        wait: wait_base | None = None,
    ) -> None:
        self.model = model
        self.fallback_model = fallback_model
        self.temperature = temperature
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self._completion = completion
        self._cost_of = cost_of
        self._wait = wait if wait is not None else wait_exponential_jitter(initial=1, max=20)
        self.total_cost_usd = 0.0

    @classmethod
    def from_settings(cls, settings: Settings) -> "LiteLLMClient":
        return cls(
            settings.llm_model,
            fallback_model=settings.llm_fallback_model,
            temperature=settings.llm_temperature,
            timeout_s=settings.llm_timeout_s,
            max_retries=settings.llm_max_retries,
        )

    # --- plain completion ---------------------------------------------------------------

    def _call(self, model: str, messages: Sequence[Message]) -> Any:
        retrying = Retrying(
            retry=retry_if_exception_type(RETRYABLE),
            stop=stop_after_attempt(self.max_retries),
            wait=self._wait,
            reraise=False,
        )
        return retrying(
            self._completion,
            model=model,
            messages=_as_dicts(messages),
            temperature=self.temperature,
            timeout=self.timeout_s,
        )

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
        cost = float(self._cost_of(raw) or 0.0)
        self.total_cost_usd += cost
        return LLMResponse(
            text=raw.choices[0].message.content or "",
            model=chosen,
            prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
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
