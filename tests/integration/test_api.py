import json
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
