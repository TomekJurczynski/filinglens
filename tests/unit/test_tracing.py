"""Tracing: spans, redaction of secrets, the JSONL sink, failing sinks, the Langfuse exporter."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
import structlog

from filinglens.observability.langfuse import LangfuseSink
from filinglens.observability.tracing import (
    REDACTED,
    JsonlSink,
    MultiSink,
    Trace,
    scrub,
)


@pytest.fixture(autouse=True)
def _default_logging() -> None:
    """Another test may leave structlog writing to a closed capture stream."""
    structlog.reset_defaults()


def test_a_trace_records_spans_with_latency_attributes_and_total_cost() -> None:
    trace = Trace("abc123", "ask", tags={"company": "apple"})
    with trace.span("retrieval", mode="hybrid_rerank") as span:
        span.set(chunk_ids=["a", "b"])
    with trace.span("synthesis") as span:
        span.set(prompt_tokens=100, completion_tokens=20, cost_usd=0.002)
    trace.finish()
    data = trace.to_dict()
    assert [s["name"] for s in data["spans"]] == ["retrieval", "synthesis"]
    assert data["spans"][0]["attributes"] == {"mode": "hybrid_rerank", "chunk_ids": ["a", "b"]}
    assert data["cost_usd"] == pytest.approx(0.002)
    assert data["tags"] == {"company": "apple"} and data["status"] == "ok"


def test_a_failing_span_is_marked_and_the_error_still_propagates() -> None:
    trace = Trace("t", "ask")
    with pytest.raises(ValueError), trace.span("synthesis"):
        raise ValueError("boom")
    assert trace.spans[0].status == "error" and trace.spans[0].attributes["error"] == "ValueError"


def test_a_disabled_trace_accepts_the_same_calls_and_records_nothing() -> None:
    trace = Trace.disabled()
    with trace.span("retrieval") as span:
        span.set(x=1)
    trace.finish()
    assert trace.spans == [] and trace.export(JsonlSink(Path("/nonexistent"))) is None


def test_secrets_are_redacted_by_key_and_by_shape() -> None:
    cleaned = scrub(
        {
            "api_key": "whatever",
            "Authorization": "Bearer abc",
            "note": "used gsk_abcdefgh12345 and sk-ant-abcdef123456 here",
            "prompt_tokens": 12,
            "nested": {"secret": "x", "ok": ["Bearer zzz", "fine"]},
        }
    )
    assert cleaned["api_key"] == cleaned["Authorization"] == REDACTED
    assert "gsk_" not in cleaned["note"] and "sk-ant" not in cleaned["note"]
    assert cleaned["prompt_tokens"] == 12  # "tokens" are numbers, not secrets
    assert cleaned["nested"] == {"secret": REDACTED, "ok": [REDACTED, "fine"]}


def test_span_attributes_and_tags_are_scrubbed_on_the_way_in() -> None:
    trace = Trace("t", "ask", tags={"api_key": "k"})
    with trace.span("s", authorization="Bearer x") as span:
        span.set(detail="key gsk_abcdefgh12345")
    trace.finish(error="failed with sk-abcdefgh1234")
    data = json.dumps(trace.to_dict())
    assert "gsk_" not in data and "Bearer x" not in data and "sk-abcdefgh" not in data


def test_the_jsonl_sink_appends_one_line_per_trace_in_a_daily_file(tmp_path: Path) -> None:
    sink = JsonlSink(tmp_path / "traces")
    for name in ("one", "two"):
        trace = Trace(name, "ask")
        trace.finish()
        trace.export(sink)
    files = list((tmp_path / "traces").glob("*.jsonl"))
    assert len(files) == 1
    lines = [json.loads(x) for x in files[0].read_text(encoding="utf-8").splitlines()]
    assert [x["trace_id"] for x in lines] == ["one", "two"]


class BrokenSink:
    def write(self, trace: dict[str, Any]) -> None:
        raise OSError("disk full")


def test_a_failing_sink_never_breaks_the_request(tmp_path: Path) -> None:
    trace = Trace("t", "ask")
    trace.finish()
    trace.export(BrokenSink())  # no exception
    sink = MultiSink(BrokenSink(), JsonlSink(tmp_path))
    trace.export(sink)  # the second sink still gets it
    assert list(tmp_path.glob("*.jsonl"))


@respx.mock
def test_langfuse_exporter_posts_a_batch_with_basic_auth_and_no_sdk() -> None:
    route = respx.post("https://lf.example/api/public/ingestion").mock(
        return_value=httpx.Response(207, json={"successes": [], "errors": []})
    )
    trace = Trace("tid", "ask", tags={"company": "apple"})
    with trace.span("retrieval") as span:
        span.set(chunk_ids=["a"])
    with trace.span("synthesis") as span:
        span.set(model="m", prompt_tokens=10, completion_tokens=5, cost_usd=0.001)
    trace.finish()
    LangfuseSink("https://lf.example/", "pk-test", "sk-test").write(trace.to_dict())
    request = route.calls.last.request
    batch = json.loads(request.content)["batch"]
    assert [e["type"] for e in batch] == ["trace-create", "span-create", "generation-create"]
    assert batch[2]["body"]["usage"]["input"] == 10 and batch[2]["body"]["model"] == "m"
    assert request.headers["authorization"].startswith("Basic ")
    assert "sk-test" not in request.content.decode()  # the key is in the header only


@respx.mock
def test_a_langfuse_outage_is_logged_not_raised() -> None:
    respx.post("https://lf.example/api/public/ingestion").mock(return_value=httpx.Response(500))
    trace = Trace("tid", "ask")
    trace.finish()
    trace.export(LangfuseSink("https://lf.example", "pk", "sk"))  # no exception
