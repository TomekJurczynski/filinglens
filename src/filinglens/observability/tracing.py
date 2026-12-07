"""A small tracer with no external service.

A `Trace` is one request (its id is the request id). It holds `Span`s, one per pipeline stage
(retrieval, synthesis, guard; for a report the same stages per area), each with its latency and
attributes: tokens, cost, model, chunk ids, the guard outcome. When the request ends the trace is
handed to a `TraceSink`: by default `JsonlSink` appends one JSON line to a daily file; Langfuse is
an optional second sink (observability/langfuse.py).

What is never recorded: API keys, and the text of prompts, questions and answers, unless the
`debug` flag of the trace is on. Attributes that look like secrets are redacted on the way in
(`scrub`), so a careless call site cannot leak one into a file.

A disabled trace (`Trace.disabled()`) accepts the same calls and records nothing, so the core code
needs no `if trace:` checks.
"""

import json
import re
import threading
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

import structlog

log = structlog.get_logger("tracing")

REDACTED = "[redacted]"
_SECRET_KEYS = re.compile(r"api[_-]?key|authorization|secret|password|passwd|credential", re.I)
_SECRET_VALUES = re.compile(r"(sk-[A-Za-z0-9_-]{8,}|gsk_[A-Za-z0-9]{8,}|pk-lf-\S+|Bearer\s+\S+)")


def scrub(value: Any, key: str = "") -> Any:
    """`value` with secrets replaced: by the name of its key, or by what the text looks like."""
    if _SECRET_KEYS.search(key):
        return REDACTED
    if isinstance(value, str):
        return _SECRET_VALUES.sub(REDACTED, value)
    if isinstance(value, Mapping):
        return {str(k): scrub(v, str(k)) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [scrub(v) for v in value]
    return value


@dataclass
class Span:
    name: str
    started_ms: int = 0  # offset from the start of the trace
    latency_ms: int = 0
    status: str = "ok"  # "ok" or "error"
    attributes: dict[str, Any] = field(default_factory=dict)

    def set(self, **attributes: Any) -> None:
        self.attributes.update({k: scrub(v, k) for k, v in attributes.items()})


class TraceSink(Protocol):
    def write(self, trace: dict[str, Any]) -> None: ...


class Trace:
    def __init__(
        self,
        trace_id: str,
        name: str,
        *,
        tags: Mapping[str, Any] | None = None,
        debug: bool = False,
        enabled: bool = True,
    ) -> None:
        self.trace_id = trace_id
        self.name = name
        self.debug = debug  # when true, call sites may add prompts and texts
        self.enabled = enabled
        self.tags: dict[str, Any] = {k: scrub(v, k) for k, v in (tags or {}).items()}
        self.spans: list[Span] = []
        self.status = "ok"
        self.cost_usd = 0.0
        self.error = ""
        self.started_at = datetime.now(UTC)
        self._t0 = time.perf_counter()
        self._lock = threading.Lock()
        self._latency_ms = 0

    @classmethod
    def disabled(cls) -> "Trace":
        return cls("", "", enabled=False)

    @contextmanager
    def span(self, name: str, **attributes: Any) -> Iterator[Span]:
        span = Span(name, started_ms=int((time.perf_counter() - self._t0) * 1000))
        span.set(**attributes)
        start = time.perf_counter()
        try:
            yield span
        except BaseException as error:
            span.status = "error"
            span.attributes["error"] = type(error).__name__
            raise
        finally:
            span.latency_ms = int((time.perf_counter() - start) * 1000)
            if self.enabled:
                with self._lock:
                    self.spans.append(span)

    def finish(self, *, status: str = "ok", cost_usd: float | None = None, error: str = "") -> None:
        self.status = status
        self.error = scrub(error)
        self.cost_usd = (
            cost_usd
            if cost_usd is not None
            else sum(s.attributes.get("cost_usd", 0.0) for s in self.spans)
        )
        self._latency_ms = int((time.perf_counter() - self._t0) * 1000)

    def to_dict(self) -> dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "name": self.name,
            "started_at": self.started_at.isoformat(timespec="milliseconds"),
            "latency_ms": self._latency_ms,
            "status": self.status,
            "error": self.error,
            "cost_usd": round(self.cost_usd, 6),
            "tags": self.tags,
            "spans": [
                {
                    "name": s.name,
                    "started_ms": s.started_ms,
                    "latency_ms": s.latency_ms,
                    "status": s.status,
                    "attributes": s.attributes,
                }
                for s in self.spans
            ],
        }

    def export(self, sink: TraceSink | None) -> None:
        """Hand the finished trace to the sink. A failing sink is logged, never raised: tracing
        must not break a request."""
        if not self.enabled or sink is None:
            return
        try:
            sink.write(self.to_dict())
        except Exception as error:
            log.warning("trace_export_failed", error=type(error).__name__, trace_id=self.trace_id)


class JsonlSink:
    """Appends one JSON line per trace to `<directory>/<YYYY-MM-DD>.jsonl`."""

    def __init__(self, directory: Path) -> None:
        self._dir = directory
        self._lock = threading.Lock()

    def write(self, trace: dict[str, Any]) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        path = self._dir / f"{trace['started_at'][:10]}.jsonl"
        line = json.dumps(trace, ensure_ascii=False)
        with self._lock, path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")


class MultiSink:
    def __init__(self, *sinks: TraceSink) -> None:
        self._sinks = sinks

    def write(self, trace: dict[str, Any]) -> None:
        for sink in self._sinks:
            try:
                sink.write(trace)
            except Exception as error:
                log.warning(
                    "trace_sink_failed", sink=type(sink).__name__, error=type(error).__name__
                )
