import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from filinglens.api.deps import Deps
from filinglens.api.main import create_app
from filinglens.config import Settings
from filinglens.core.llm import LLMUnavailableError
from filinglens.ingestion.manifest import manifest_path, new_manifest, read_manifest, write_manifest
from filinglens.ingestion.pipeline import ingest_folder
from filinglens.retrieval.vector_store import ChromaVectorStore
from tests.fakes import FakeLLM, FakeReranker, HashingEmbedder
from tests.unit.test_llm import rate_limit

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "mini_10k.html"
EMBEDDER = HashingEmbedder()
UA = "Test Person test@example.com"


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "sec_user_agent": UA,
        "data_dir": tmp_path / "data",
        "chroma_dir": tmp_path / "data" / "index" / "chroma",
        "embed_model": "fake/hashing-embedder",
        "embed_model_revision": "test",
        "llm_model": "fake/llm",
        "min_relevance_score": 0.2,
        "facts_db": tmp_path / "data" / "index" / "facts.sqlite",
        **overrides,
    }
    return Settings(_env_file=None, **values)  # type: ignore[arg-type]


@pytest.fixture
def indexed(tmp_path: Path) -> Settings:
    """A real Chroma index of the fixture filing, built with the fake embedder."""
    settings = make_settings(tmp_path)
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "mini_10-K_2026.html").write_text(FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
    manifest = new_manifest("fake/hashing-embedder", "test", 900, 120, 1)
    store = ChromaVectorStore(settings.chroma_dir, manifest.collection)
    ingest_folder(raw, store=store, embedder=EMBEDDER, manifest=manifest, batch_size=8)
    write_manifest(manifest_path(settings.data_dir), manifest)
    return settings


def client(settings: Settings, llm: FakeLLM | None = None) -> TestClient:
    deps = Deps(
        settings,
        embedder_factory=lambda: EMBEDDER,
        llm_factory=lambda: llm or FakeLLM([]),
        reranker_factory=FakeReranker,
    )
    return TestClient(create_app(deps), raise_server_exceptions=False)


def answer_json(chunk_id: str, quote: str, *, insufficient: bool = False) -> str:
    return json.dumps(
        {
            "answer": "Cybersecurity incidents could disrupt operations.",
            "citations": [{"chunk_id": chunk_id, "quote": quote}],
            "insufficient_evidence": insufficient,
        }
    )


def first_chunk_id(settings: Settings) -> str:
    manifest = read_manifest(manifest_path(settings.data_dir))
    assert manifest is not None
    store = ChromaVectorStore(settings.chroma_dir, manifest.collection)
    chunks = store.chunks_of({"company": "mini"})
    return next(c.chunk_id for c in chunks if "Cybersecurity incidents" in c.text)


def test_health_has_a_request_id_header(indexed: Settings) -> None:
    response = client(indexed).get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert len(response.headers["X-Request-ID"]) > 5


def test_request_id_from_the_caller_is_echoed(indexed: Settings) -> None:
    response = client(indexed).get("/health", headers={"X-Request-ID": "abc123"})
    assert response.headers["X-Request-ID"] == "abc123"


def test_ready_and_companies(indexed: Settings) -> None:
    c = client(indexed)
    ready = c.get("/ready").json()
    assert ready["status"] == "ready" and ready["companies"] == 1
    info = c.get("/companies").json()
    assert info[0]["name"] == "mini" and info[0]["documents"] == ["mini_10-K_2026"]
    assert info[0]["chunks"] > 0 and info[0]["index_version"] == 1


def test_not_ready_without_an_index(tmp_path: Path) -> None:
    response = client(make_settings(tmp_path)).get("/ready")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "not_ready"


def test_not_ready_when_the_index_was_built_with_other_settings(indexed: Settings) -> None:
    other = indexed.model_copy(update={"chunk_size": 600})
    response = client(other).get("/ready")
    assert response.status_code == 503
    assert "make reindex" in response.json()["error"]["message"]


def test_ask_returns_an_answer_with_a_citation_and_meta(indexed: Settings) -> None:
    quote = "Cybersecurity incidents could disrupt operations."
    llm = FakeLLM([answer_json(first_chunk_id(indexed), quote)])
    response = client(indexed, llm).post(
        "/ask",
        json={
            "ticker": "MINI",
            "question": "Could cybersecurity incidents disrupt operations?",
            "mode": "vector",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["answer"]["insufficient_evidence"] is False
    citation = body["answer"]["citations"][0]
    assert citation["quote"] == quote
    assert citation["source_label"].startswith("mini_10-K_2026, Item 1A, para ")
    assert body["answer"]["periods"] == [
        {"company": "mini", "fiscal_year": 2026, "period_end": "2026-01-31"}
    ]
    assert body["meta"]["prompt_version"] == "qa_v1"
    assert body["meta"]["request_id"] == response.headers["X-Request-ID"]
    assert float(response.headers["X-Cost-USD"]) > 0


def test_prompt_wraps_excerpts_in_document_tags_with_period(indexed: Settings) -> None:
    llm = FakeLLM([answer_json("none", "x")])
    client(indexed, llm).post(
        "/ask",
        json={
            "ticker": "MINI",
            "question": "Could cybersecurity incidents disrupt?",
            "mode": "vector",
        },
    )
    prompt = llm.calls[0]["messages"][-1]["content"]  # type: ignore[index]
    assert '<document chunk_id="' in prompt
    assert 'period="FY2026, ended 2026-01-31"' in prompt
    assert "Question: Could cybersecurity incidents disrupt?" in prompt


def test_below_the_relevance_threshold_the_llm_is_not_called(indexed: Settings) -> None:
    strict = indexed.model_copy(update={"min_relevance_score": 0.99})
    llm = FakeLLM([])
    response = client(strict, llm).post(
        "/ask",
        json={
            "ticker": "MINI",
            "question": "What is the chief executive salary?",
            "mode": "vector",
        },
    )
    body = response.json()
    assert response.status_code == 200
    assert body["answer"]["insufficient_evidence"] is True
    assert body["answer"]["citations"] == []
    assert llm.calls == []
    assert body["meta"]["cost_usd"] == 0


def test_citation_to_an_unknown_chunk_is_not_returned(indexed: Settings) -> None:
    llm = FakeLLM([answer_json("ffffffffffffffff", "made up")])
    response = client(indexed, llm).post(
        "/ask",
        json={
            "ticker": "MINI",
            "question": "Could cybersecurity incidents disrupt?",
            "mode": "vector",
        },
    )
    assert response.json()["answer"]["citations"] == []


@pytest.mark.parametrize(
    ("payload", "status", "code"),
    [
        (
            {"ticker": "NOPE", "question": "What are the risks?", "mode": "vector"},
            404,
            "company_not_found",
        ),
        ({"ticker": "MINI", "question": "hi", "mode": "vector"}, 422, "validation_error"),
        (
            {"ticker": "MINI", "question": "What are the risks?", "mode": "bm25"},
            422,
            "validation_error",
        ),
        (
            {"ticker": "MINI", "question": "What are the risks?", "use_agent": True},
            422,
            "validation_error",
        ),
    ],
)
def test_error_codes(indexed: Settings, payload: dict[str, object], status: int, code: str) -> None:
    response = client(indexed).post("/ask", json=payload)
    assert response.status_code == status
    error = response.json()["error"]
    assert error["code"] == code
    assert error["request_id"] == response.headers["X-Request-ID"]


@pytest.mark.parametrize("mode", ["hybrid", "hybrid_rerank"])
def test_hybrid_modes_are_accepted(indexed: Settings, mode: str) -> None:
    quote = "Cybersecurity incidents could disrupt operations."
    llm = FakeLLM([answer_json(first_chunk_id(indexed), quote)])
    response = client(indexed, llm).post(
        "/ask",
        json={
            "ticker": "MINI",
            "question": "Could cybersecurity incidents disrupt operations?",
            "mode": mode,
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["meta"]["mode"] == mode
    assert response.json()["answer"]["citations"][0]["quote"] == quote


def ask_with(indexed: Settings, raw_output: str) -> dict[str, object]:
    response = client(indexed, FakeLLM([raw_output])).post(
        "/ask",
        json={
            "ticker": "MINI",
            "question": "Could cybersecurity incidents disrupt operations?",
            "mode": "vector",
        },
    )
    assert response.status_code == 200, response.text
    body: dict[str, object] = response.json()
    return body


def test_guard_replaces_an_answer_with_only_invented_citations(indexed: Settings) -> None:
    body = ask_with(indexed, answer_json("0123456789abcdef", "Invented quote about nothing."))
    assert body["answer"]["insufficient_evidence"] is True  # type: ignore[index]
    assert body["answer"]["citations"] == []  # type: ignore[index]
    assert body["meta"]["dropped_citations"] == 1  # type: ignore[index]


def test_guard_drops_a_quote_that_is_not_in_the_chunk(indexed: Settings) -> None:
    body = ask_with(indexed, answer_json(first_chunk_id(indexed), "A sentence the filing lacks."))
    assert body["answer"]["insufficient_evidence"] is True  # type: ignore[index]
    assert body["meta"]["dropped_citations"] == 1  # type: ignore[index]


def test_guard_rejects_an_answer_with_a_number_that_is_not_in_the_source(
    indexed: Settings,
) -> None:
    quote = "Cybersecurity incidents could disrupt operations."
    raw = json.dumps(
        {
            "answer": "Cybersecurity incidents cost $48,213 million last year.",
            "citations": [{"chunk_id": first_chunk_id(indexed), "quote": quote}],
            "insufficient_evidence": False,
        }
    )
    body = ask_with(indexed, raw)
    assert body["answer"]["insufficient_evidence"] is True  # type: ignore[index]
    assert body["meta"]["dropped_citations"] == 0  # type: ignore[index]


def test_valid_answer_reports_zero_dropped_citations(indexed: Settings) -> None:
    quote = "Cybersecurity incidents could disrupt operations."
    body = ask_with(indexed, answer_json(first_chunk_id(indexed), quote))
    assert body["meta"]["dropped_citations"] == 0  # type: ignore[index]


def test_chunk_endpoint_returns_the_full_chunk(indexed: Settings) -> None:
    chunk_id = first_chunk_id(indexed)
    response = client(indexed).get(f"/chunks/{chunk_id}")
    assert response.status_code == 200
    body = response.json()
    assert body["chunk_id"] == chunk_id
    assert body["company"] == "mini"
    assert len(body["text"]) > 20
    assert body["source_label"].startswith("mini_10-K_2026, Item ")
    assert body["year"] == 2026


def test_unknown_chunk_is_404(indexed: Settings) -> None:
    response = client(indexed).get("/chunks/0123456789abcdef")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "chunk_not_found"


def test_llm_provider_down_is_a_502(indexed: Settings) -> None:
    llm = FakeLLM([rate_limit()] * 3)
    response = client(indexed, llm).post(
        "/ask",
        json={
            "ticker": "MINI",
            "question": "Could cybersecurity incidents disrupt?",
            "mode": "vector",
        },
    )
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "llm_unavailable"
    assert issubclass(LLMUnavailableError, RuntimeError)


def test_invalid_model_output_twice_is_a_502(indexed: Settings) -> None:
    llm = FakeLLM(["nonsense", "still nonsense"])
    response = client(indexed, llm).post(
        "/ask",
        json={
            "ticker": "MINI",
            "question": "Could cybersecurity incidents disrupt?",
            "mode": "vector",
        },
    )
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "llm_invalid_output"


def test_missing_llm_model_is_a_config_error(indexed: Settings) -> None:
    response = client(indexed.model_copy(update={"llm_model": ""})).post(
        "/ask", json={"ticker": "MINI", "question": "What are the risks?", "mode": "vector"}
    )
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "config_error"


def report_json(chunk_id: str, quote: str) -> str:
    finding = {
        "title": "Cybersecurity exposure",
        "severity": "Medium",
        "explanation": "Cybersecurity incidents could disrupt operations.",
        "citations": [{"chunk_id": chunk_id, "quote": quote}],
    }
    return json.dumps({"executive_summary": "", "risks": [finding], "growth_opportunities": []})


def test_report_returns_guarded_findings_and_run_meta(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, min_relevance_score=0.0)
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "mini_10-K_2026.html").write_text(FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
    manifest = new_manifest("fake/hashing-embedder", "test", 900, 120, 1)
    store = ChromaVectorStore(settings.chroma_dir, manifest.collection)
    ingest_folder(raw, store=store, embedder=EMBEDDER, manifest=manifest, batch_size=8)
    write_manifest(manifest_path(settings.data_dir), manifest)
    chunk_id = first_chunk_id(settings)
    llm = FakeLLM(
        [report_json(chunk_id, "Cybersecurity incidents"), '{"executive_summary": "One risk."}']
    )
    response = client(settings, llm).post(
        "/report", json={"ticker": "MINI", "use_agent": False, "areas": ["regulatory_legal"]}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["report"]["risks"][0]["citations"][0]["chunk_id"] == chunk_id
    assert body["report"]["executive_summary"] == "One risk."
    assert body["meta"]["prompt_version"] == "report_v1"
    assert float(response.headers["X-Cost-USD"]) == pytest.approx(0.002)


@pytest.mark.parametrize(
    ("payload", "status", "code"),
    [
        ({"ticker": "MINI"}, 422, "validation_error"),  # use_agent defaults to true: not yet
        ({"ticker": "MINI", "use_agent": False, "areas": ["nope"]}, 422, "validation_error"),
        ({"ticker": "NOPE", "use_agent": False}, 404, "company_not_found"),
    ],
)
def test_report_error_codes(
    indexed: Settings, payload: dict[str, object], status: int, code: str
) -> None:
    response = client(indexed).post("/report", json=payload)
    assert (response.status_code, response.json()["error"]["code"]) == (status, code)


# --- tracing (4.6) ------------------------------------------------------------------------------


def trace_lines(settings: Settings) -> list[dict[str, object]]:
    folder = settings.data_dir / "traces"
    files = sorted(folder.glob("*.jsonl")) if folder.exists() else []
    return [json.loads(x) for f in files for x in f.read_text(encoding="utf-8").splitlines()]


def ask_traced(settings: Settings, llm: FakeLLM) -> tuple[object, dict[str, object]]:
    response = client(settings, llm).post(
        "/ask",
        json={
            "ticker": "MINI",
            "question": "Could cybersecurity incidents disrupt operations?",
            "mode": "vector",
        },
    )
    return response, (trace_lines(settings) or [{}])[-1]


def test_ask_writes_a_local_trace_with_stages_tokens_cost_chunks_and_guard(
    indexed: Settings,
) -> None:
    quote = "Cybersecurity incidents could disrupt operations."
    llm = FakeLLM([answer_json(first_chunk_id(indexed), quote)])
    response, trace = ask_traced(indexed, llm)
    assert response.status_code == 200  # type: ignore[attr-defined]
    assert response.headers["X-Trace-Id"] == response.headers["X-Request-ID"]  # type: ignore[attr-defined]
    assert trace["trace_id"] == response.headers["X-Request-ID"]  # type: ignore[attr-defined]
    spans = {s["name"]: s["attributes"] for s in trace["spans"]}  # type: ignore[attr-defined]
    assert list(spans) == ["retrieval", "synthesis", "guard"]
    assert spans["retrieval"]["chunk_ids"] and "best_vector_score" in spans["retrieval"]
    assert spans["synthesis"]["prompt_tokens"] == 10 and spans["synthesis"]["cost_usd"] > 0
    assert spans["guard"]["outcome"] == "answered" and spans["guard"]["kept"]
    assert trace["cost_usd"] == pytest.approx(  # type: ignore[arg-type]
        float(response.headers["X-Cost-USD"])  # type: ignore[attr-defined]
    )
    assert trace["tags"]["company"] == "mini"  # type: ignore[index]


def test_the_trace_has_no_prompt_or_question_text_unless_debug_is_on(
    indexed: Settings, tmp_path: Path
) -> None:
    quote = "Cybersecurity incidents could disrupt operations."
    _, plain = ask_traced(indexed, FakeLLM([answer_json(first_chunk_id(indexed), quote)]))
    text = json.dumps(plain)
    assert "Could cybersecurity incidents" not in text and "<document" not in text
    assert plain["tags"]["question_chars"] == len(  # type: ignore[index]
        "Could cybersecurity incidents disrupt operations?"
    )

    debug = indexed.model_copy(update={"trace_debug": True, "trace_dir": tmp_path / "debug"})
    client(debug, FakeLLM([answer_json(first_chunk_id(indexed), quote)])).post(
        "/ask",
        json={"ticker": "MINI", "question": "Could cybersecurity incidents?", "mode": "vector"},
    )
    written = next((tmp_path / "debug").glob("*.jsonl")).read_text(encoding="utf-8")
    assert "<document" in written  # the prompt is there only with the flag


def test_a_refusal_and_an_llm_failure_are_traced_too(indexed: Settings) -> None:
    gate = indexed.model_copy(update={"min_relevance_score": 0.99})
    response = client(gate).post(
        "/ask", json={"ticker": "MINI", "question": "Unrelated words here", "mode": "vector"}
    )
    assert response.status_code == 200
    spans = {s["name"]: s["attributes"] for s in trace_lines(indexed)[-1]["spans"]}  # type: ignore[attr-defined]
    assert spans["guard"]["outcome"] == "relevance_gate" and "synthesis" not in spans

    failing = FakeLLM([rate_limit()] * 5, max_retries=1)
    response = client(indexed, failing).post(
        "/ask",
        json={"ticker": "MINI", "question": "Could cybersecurity incidents?", "mode": "vector"},
    )
    assert response.status_code == 502
    last = trace_lines(indexed)[-1]
    assert last["status"] == "error" and "LLMUnavailableError" in str(last["error"])


def test_report_is_traced_per_area_and_tracing_can_be_switched_off(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, min_relevance_score=0.0)
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "mini_10-K_2026.html").write_text(FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
    manifest = new_manifest("fake/hashing-embedder", "test", 900, 120, 1)
    store = ChromaVectorStore(settings.chroma_dir, manifest.collection)
    ingest_folder(raw, store=store, embedder=EMBEDDER, manifest=manifest, batch_size=8)
    write_manifest(manifest_path(settings.data_dir), manifest)
    chunk_id = first_chunk_id(settings)
    llm = FakeLLM(
        [report_json(chunk_id, "Cybersecurity incidents"), '{"executive_summary": "One risk."}']
    )
    payload = {"ticker": "MINI", "use_agent": False, "areas": ["regulatory_legal"]}
    assert client(settings, llm).post("/report", json=payload).status_code == 200
    trace = trace_lines(settings)[-1]
    names = [s["name"] for s in trace["spans"]]  # type: ignore[attr-defined]
    assert names == ["retrieval", "synthesis", "guard", "summary"]
    assert trace["name"] == "report" and trace["cost_usd"] == pytest.approx(0.002)

    off = settings.model_copy(update={"trace_enabled": False, "data_dir": tmp_path / "other"})
    llm2 = FakeLLM(
        [report_json(chunk_id, "Cybersecurity incidents"), '{"executive_summary": "One risk."}']
    )
    response = client(off, llm2).post("/report", json=payload)
    assert "X-Trace-Id" not in response.headers and not (tmp_path / "other").exists()


def test_langfuse_needs_keys_and_is_off_by_default(tmp_path: Path) -> None:
    assert make_settings(tmp_path).langfuse_enabled is False
    with pytest.raises(ValueError, match="LANGFUSE_PUBLIC_KEY"):
        make_settings(tmp_path, langfuse_enabled=True)


# --- compare (4.8) ------------------------------------------------------------------------------


@pytest.fixture
def two_companies(tmp_path: Path) -> Settings:
    """Two indexed companies (the fixture filing under two tickers)."""
    settings = make_settings(tmp_path, min_relevance_score=0.0)
    raw = tmp_path / "raw"
    raw.mkdir()
    for ticker in ("mini", "other"):
        text = FIXTURE.read_text(encoding="utf-8")
        (raw / f"{ticker}_10-K_2026.html").write_text(text, encoding="utf-8")
    manifest = new_manifest("fake/hashing-embedder", "test", 900, 120, 1)
    store = ChromaVectorStore(settings.chroma_dir, manifest.collection)
    ingest_folder(raw, store=store, embedder=EMBEDDER, manifest=manifest, batch_size=8)
    write_manifest(manifest_path(settings.data_dir), manifest)
    return settings


def compare_json(settings: Settings) -> str:
    manifest = read_manifest(manifest_path(settings.data_dir))
    assert manifest is not None
    store = ChromaVectorStore(settings.chroma_dir, manifest.collection)
    companies = []
    for company in ("mini", "other"):
        chunk_id = next(
            c.chunk_id for c in store.chunks_of({"company": company}) if "Cybersecurity" in c.text
        )
        finding = {
            "title": "Cybersecurity exposure",
            "severity": "Medium",
            "explanation": "Cybersecurity incidents could disrupt operations.",
            "citations": [{"chunk_id": chunk_id, "quote": "Cybersecurity incidents"}],
        }
        companies.append({"company": company, "findings": [finding]})
    return json.dumps({"summary": "Both face cyber risk.", "companies": companies})


def test_compare_returns_findings_per_company_periods_headers_and_a_trace(
    two_companies: Settings,
) -> None:
    llm = FakeLLM([compare_json(two_companies)])
    response = client(two_companies, llm).post(
        "/compare", json={"tickers": ["MINI", "OTHER"], "aspect": "cybersecurity risk"}
    )
    assert response.status_code == 200
    body = response.json()
    assert set(body["per_company"]) == {"mini", "other"}
    assert all(len(f) == 1 for f in body["per_company"].values())
    assert body["summary"] == "Both face cyber risk."
    assert {p["company"] for p in body["periods"]} == {"mini", "other"}
    assert body["meta"]["prompt_version"] == "compare_v2"
    assert len(llm.calls) == 1
    assert float(response.headers["X-Cost-USD"]) == pytest.approx(0.001)
    trace = trace_lines(two_companies)[-1]
    assert trace["name"] == "compare" and trace["trace_id"] == response.headers["X-Trace-Id"]


@pytest.mark.parametrize(
    ("payload", "status", "code"),
    [
        ({"tickers": ["MINI", "mini"], "aspect": "cybersecurity risk"}, 422, "validation_error"),
        ({"tickers": ["MINI"], "aspect": "cybersecurity risk"}, 422, "validation_error"),
        ({"tickers": ["MINI", "NOPE"], "aspect": "cybersecurity risk"}, 404, "company_not_found"),
    ],
)
def test_compare_error_codes(
    two_companies: Settings, payload: dict[str, object], status: int, code: str
) -> None:
    response = client(two_companies).post("/compare", json=payload)
    assert (response.status_code, response.json()["error"]["code"]) == (status, code)


def test_compare_with_the_llm_down_is_a_502(two_companies: Settings) -> None:
    llm = FakeLLM([LLMUnavailableError("down")])
    response = client(two_companies, llm).post(
        "/compare", json={"tickers": ["MINI", "OTHER"], "aspect": "cybersecurity risk"}
    )
    assert response.status_code == 502


# --- resilience (5.1) ----------------------------------------------------------------------------

ASK = {"ticker": "MINI", "question": "Could cybersecurity incidents disrupt?", "mode": "vector"}


def with_settings(settings: Settings, **overrides: object) -> Settings:
    return settings.model_copy(update=overrides)


@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "wrong"}, {"X-API-Key": ""}])
def test_a_set_api_key_is_required(indexed: Settings, headers: dict[str, str]) -> None:
    app = client(with_settings(indexed, api_key="s3cret"))
    for method, path in [("get", "/companies"), ("post", "/ask"), ("get", "/docs")]:
        response = app.request(method, path, headers=headers)
        assert response.status_code == 401, path
        assert response.json()["error"]["code"] == "unauthorized"
        assert response.json()["error"]["request_id"] == response.headers["X-Request-ID"]
    assert "s3cret" not in response.text


def test_the_right_key_passes_and_health_needs_none(indexed: Settings) -> None:
    app = client(with_settings(indexed, api_key="s3cret"))
    assert app.get("/companies", headers={"X-API-Key": "s3cret"}).status_code == 200
    assert app.get("/health").status_code == 200
    assert app.get("/ready").status_code == 200


def test_model_calls_over_the_rate_limit_get_429(indexed: Settings) -> None:
    app = client(with_settings(indexed, rate_limit="2/minute"))
    unknown = {**ASK, "ticker": "NOPE"}  # counted, but costs nothing
    assert [app.post("/ask", json=unknown).status_code for _ in range(2)] == [404, 404]
    response = app.post("/compare", json={"tickers": ["A", "B"], "aspect": "risk"})
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "rate_limited"
    assert 0 < int(response.headers["Retry-After"]) <= 60
    assert app.get("/companies").status_code == 200  # reading is not limited


def test_requests_without_the_key_do_not_use_up_the_limit(indexed: Settings) -> None:
    app = client(with_settings(indexed, rate_limit="1/minute", api_key="s3cret"))
    assert app.post("/ask", json=ASK).status_code == 401
    right = {"X-API-Key": "s3cret"}
    assert app.post("/ask", json={**ASK, "ticker": "NOPE"}, headers=right).status_code == 404


class SlowLLM(FakeLLM):
    def complete_structured(self, *args: object, **kwargs: object):  # type: ignore[no-untyped-def, override]
        time.sleep(4)
        raise LLMUnavailableError("too late anyway")


@pytest.mark.parametrize(
    ("path", "payload"),
    [
        ("/ask", ASK),
        ("/report", {"ticker": "MINI", "use_agent": False, "areas": ["regulatory_legal"]}),
    ],
)
def test_a_request_that_takes_too_long_gets_504_in_time(
    indexed: Settings, path: str, payload: dict[str, object]
) -> None:
    settings = with_settings(indexed, request_timeout_s=1, min_relevance_score=0.0)
    with client(settings, SlowLLM([])) as app:
        started = time.perf_counter()
        response = app.post(path, json=payload)
        elapsed = time.perf_counter() - started
    assert response.status_code == 504
    assert response.json()["error"]["code"] == "timeout"
    assert elapsed < 3, "the answer must not wait for the abandoned model call"
