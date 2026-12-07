"""UI tests: the API client against a mocked transport, and the Streamlit app with AppTest."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from streamlit.testing.v1 import AppTest

from filinglens.ui.api_client import ApiClient, ApiProblem, wait_for_job
from filinglens.ui.view import DISCLAIMER

APP = Path(__file__).resolve().parents[2] / "src" / "filinglens" / "ui" / "streamlit_app.py"

COMPANIES = [
    {
        "ticker": "MINI",
        "name": "mini",
        "documents": ["mini_10-K_2026"],
        "chunks": 4,
        "index_version": 1,
    }
]
ANSWER = {
    "answer": {
        "answer": "Cybersecurity incidents could disrupt operations.",
        "citations": [
            {
                "chunk_id": "abc123",
                "source_label": "mini_10-K_2026, Item 1A, para 2",
                "quote": "Cybersecurity incidents could disrupt operations.",
            }
        ],
        "insufficient_evidence": False,
        "periods": [{"company": "mini", "fiscal_year": 2026, "period_end": "2026-01-31"}],
    },
    "meta": {
        "request_id": "r1",
        "model": "fake/llm",
        "prompt_version": "qa_v1",
        "mode": "hybrid",
        "cost_usd": 0.002,
        "latency_ms": 1200,
        "dropped_citations": 0,
    },
}
INSUFFICIENT = {
    "answer": {
        "answer": "The indexed filings do not contain enough evidence to answer this question.",
        "citations": [],
        "insufficient_evidence": True,
        "periods": [],
    },
    "meta": {**ANSWER["meta"], "model": ""},  # type: ignore[dict-item]
}


def error(code: str, message: str, status: int) -> httpx.Response:
    body = {"error": {"code": code, "message": message, "request_id": "rq1"}}
    return httpx.Response(status, json=body)


def api(handler: Any) -> ApiClient:
    return ApiClient("http://api.test", "secret", transport=httpx.MockTransport(handler))


# --- client ----------------------------------------------------------------------------------


def test_client_sends_the_api_key_and_parses_companies() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=COMPANIES)

    assert api(handler).companies() == COMPANIES
    assert seen[0].headers["X-API-Key"] == "secret"


def test_ask_returns_the_body_and_the_cost_header() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content) == {
            "ticker": "MINI",
            "question": "What?",
            "mode": "hybrid",
        }
        return httpx.Response(200, json=ANSWER, headers={"X-Cost-USD": "0.002000"})

    result = api(handler).ask("MINI", "What?", "hybrid")
    assert result.cost_usd == 0.002
    assert result.body["answer"]["citations"][0]["chunk_id"] == "abc123"


def test_api_errors_become_problems_with_code_message_and_request_id() -> None:
    client = api(lambda _r: error("company_not_found", "No documents for 'X'.", 404))
    with pytest.raises(ApiProblem) as caught:
        client.ask("X", "What?", "hybrid")
    assert (caught.value.code, caught.value.status, caught.value.request_id) == (
        "company_not_found",
        404,
        "rq1",
    )
    assert "No documents" in caught.value.message


def test_a_non_json_error_still_gives_a_problem() -> None:
    client = api(lambda _r: httpx.Response(500, text="oops"))
    with pytest.raises(ApiProblem) as caught:
        client.companies()
    assert caught.value.code == "http_error"


def test_an_unreachable_api_says_how_to_start_it() -> None:
    def handler(_r: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(ApiProblem) as caught:
        api(handler).companies()
    assert caught.value.code == "api_unreachable"
    assert "make api" in caught.value.message


def test_upload_posts_a_multipart_form_and_returns_the_job_id() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/ingest"
        assert request.headers["content-type"].startswith("multipart/form-data")
        body = request.content.decode("latin-1")
        assert 'name="ticker"' in body and 'name="fiscal_year"' in body and "2026" in body
        return httpx.Response(202, json={"job_id": "j1", "status": "queued"})

    assert api(handler).upload(b"<html/>", "a.html", "text/html", "MINI", "10-K", 2026) == "j1"


def test_wait_for_job_polls_until_done() -> None:
    states = iter(["queued", "running", "done"])

    def handler(_r: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"job_id": "j1", "status": next(states), "chunks": 4})

    sleeps: list[float] = []
    seen: list[str] = []
    job = wait_for_job(
        api(handler), "j1", sleep=sleeps.append, on_status=lambda j: seen.append(j["status"])
    )
    assert job["status"] == "done"
    assert seen == ["queued", "running", "done"]
    assert len(sleeps) == 2


def test_wait_for_job_stops_on_failure_and_on_timeout() -> None:
    failed = api(lambda _r: httpx.Response(200, json={"job_id": "j", "status": "failed"}))
    assert wait_for_job(failed, "j", sleep=lambda _s: None)["status"] == "failed"
    stuck = api(lambda _r: httpx.Response(200, json={"job_id": "j", "status": "running"}))
    with pytest.raises(ApiProblem, match="still running"):
        wait_for_job(stuck, "j", timeout_s=3, sleep=lambda _s: None)


# --- the app ---------------------------------------------------------------------------------


def run_app(handler: Any) -> AppTest:
    at = AppTest.from_file(str(APP), default_timeout=30)
    at.session_state["api_client"] = api(handler)
    return at.run()


def routes(**responses: httpx.Response) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        return responses[request.url.path]

    return handler


def ask_button(at: AppTest) -> Any:
    return next(b for b in at.button if b.label == "Ask")


def captions(at: AppTest) -> list[str]:
    return [c.value for c in at.caption]


def test_disclaimer_is_in_the_footer() -> None:
    at = run_app(routes(**{"/companies": httpx.Response(200, json=COMPANIES)}))
    assert not at.exception
    assert DISCLAIMER in captions(at)


def test_companies_tab_lists_documents() -> None:
    at = run_app(routes(**{"/companies": httpx.Response(200, json=COMPANIES)}))
    frame = at.dataframe[0].value
    assert frame["Ticker"][0] == "MINI"
    assert frame["Documents"][0] == "mini_10-K_2026"
    assert frame["Chunks"][0] == 4


def test_empty_index_invites_the_first_upload() -> None:
    at = run_app(
        routes(**{"/companies": error("not_ready", "No index yet. Run `filinglens ingest`.", 503)})
    )
    assert not at.exception
    assert any("No index yet" in i.value for i in at.info)
    assert DISCLAIMER in captions(at)


def test_asking_shows_the_answer_citations_periods_and_cost() -> None:
    at = run_app(
        routes(
            **{
                "/companies": httpx.Response(200, json=COMPANIES),
                "/ask": httpx.Response(200, json=ANSWER, headers={"X-Cost-USD": "0.002000"}),
            }
        )
    )
    at.text_area[0].set_value("Could cybersecurity incidents disrupt operations?")
    ask_button(at).click().run()
    assert not at.exception
    assert any("Cybersecurity incidents could disrupt" in m.value for m in at.markdown)
    assert any(e.label == "[1] mini_10-K_2026, Item 1A, para 2" for e in at.expander)
    assert "Periods: Mini FY2026, ended 2026-01-31" in captions(at)
    assert any("Cost $0.0020" in c for c in captions(at))
    assert DISCLAIMER in captions(at)


def test_full_excerpt_button_loads_the_chunk() -> None:
    at = run_app(
        routes(
            **{
                "/companies": httpx.Response(200, json=COMPANIES),
                "/ask": httpx.Response(200, json=ANSWER),
                "/chunks/abc123": httpx.Response(200, json={"text": "WHOLE CHUNK TEXT"}),
            }
        )
    )
    at.text_area[0].set_value("Could cybersecurity incidents disrupt operations?")
    ask_button(at).click().run()
    assert not any("WHOLE CHUNK TEXT" in t.value for t in at.text)
    next(b for b in at.button if b.label == "Show full excerpt").click().run()
    assert any("WHOLE CHUNK TEXT" in t.value for t in at.text)


def test_insufficient_evidence_gets_a_clear_warning() -> None:
    at = run_app(
        routes(
            **{
                "/companies": httpx.Response(200, json=COMPANIES),
                "/ask": httpx.Response(200, json=INSUFFICIENT),
            }
        )
    )
    at.text_area[0].set_value("What is the CEO's favourite colour?")
    ask_button(at).click().run()
    assert any("Not enough evidence" in w.value for w in at.warning)
    assert not at.expander


def test_api_error_is_shown_not_raised() -> None:
    at = run_app(
        routes(
            **{
                "/companies": httpx.Response(200, json=COMPANIES),
                "/ask": error("llm_unavailable", "The LLM provider is down.", 502),
            }
        )
    )
    at.text_area[0].set_value("Could cybersecurity incidents disrupt operations?")
    ask_button(at).click().run()
    assert not at.exception
    assert any("The LLM provider is down. (request rq1)" in e.value for e in at.error)


def test_a_too_short_question_is_not_sent() -> None:
    sent: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request.url.path)
        return httpx.Response(200, json=COMPANIES)

    at = run_app(handler)
    at.text_area[0].set_value("hi")
    ask_button(at).click().run()
    assert "/ask" not in sent
    assert any("at least 5" in w.value for w in at.warning)


# --- report page -------------------------------------------------------------------------------


def _finding(title: str, severity: str, quote: str, chunk_id: str = "abc123") -> dict[str, Any]:
    return {
        "title": title,
        "severity": severity,
        "explanation": f"{title} explained.",
        "citations": [
            {
                "chunk_id": chunk_id,
                "source_label": "mini_10-K_2026, Item 1A, para 2",
                "quote": quote,
            }
        ],
    }


REPORT = {
    "report": {
        "company": "mini",
        "executive_summary": "The main exposure is cybersecurity.",
        "risks": [
            _finding("Low risk item", "Low", "A small matter."),
            _finding("Cyber exposure", "High", "Cybersecurity incidents could disrupt operations."),
            _finding("Another high one", "High", "Same chunk, other finding."),
        ],
        "growth_opportunities": [_finding("New markets", "Medium", "We plan to expand.")],
        "dropped_findings": 2,
        "periods": [{"company": "mini", "fiscal_year": 2026, "period_end": "2026-01-31"}],
        "model": "fake/llm",
        "prompt_version": "report_v1",
    },
    "meta": {**ANSWER["meta"], "prompt_version": "report_v1"},  # type: ignore[dict-item]
}


def test_client_report_posts_without_the_agent() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/report"
        assert json.loads(request.content) == {"ticker": "MINI", "use_agent": False}
        return httpx.Response(200, json=REPORT, headers={"X-Cost-USD": "0.010000"})

    result = api(handler).report("MINI")
    assert result.cost_usd == 0.01 and result.body["report"]["company"] == "mini"


def test_report_page_groups_findings_by_severity_and_shows_the_removed_count() -> None:
    at = run_app(
        routes(
            **{
                "/companies": httpx.Response(200, json=COMPANIES),
                "/report": httpx.Response(200, json=REPORT, headers={"X-Cost-USD": "0.010000"}),
            }
        )
    )
    next(b for b in at.button if b.label == "Generate report").click()
    at.run()
    assert not at.exception
    assert "The main exposure is cybersecurity." in [m.value for m in at.markdown]
    labels = [e.label for e in at.expander]
    assert labels.index("Cyber exposure") < labels.index("Low risk item")  # High before Low
    assert any("2 findings removed by the citation check" in c for c in captions(at))
    # two findings cite the same chunk: both get their own excerpt button (distinct keys)
    assert sum(b.label == "Show full excerpt" for b in at.button) >= 3


# --- evaluation page -----------------------------------------------------------------------------


def _result(commit: str, hit5: float) -> dict[str, Any]:
    return {
        "kind": "retrieval",
        "created_at": "2026-12-07T10:00:00",
        "tag": "",
        "git": {"commit": commit, "dirty": False},
        "config": {"mode": "hybrid"},
        "dataset": {"file": "qa_v1.jsonl", "sha256": "d1", "split": "dev"},
        "metrics": {"overall": {"n": 1, "hit@5": hit5, "mrr": 0.5}},
        "questions": [{"id": "q001", "category": "factual", "scores": {"hit@5": hit5}}],
    }


def test_evaluation_tab_compares_two_runs_and_lists_the_regressed_question(tmp_path: Path) -> None:
    import os

    for i, (commit, hit5) in enumerate((("aaa1111", 1.0), ("bbb2222", 0.0))):
        path = tmp_path / f"run{i}.json"
        path.write_text(json.dumps(_result(commit, hit5)), encoding="utf-8")
        os.utime(path, (1_000 + i, 1_000 + i))  # run1 is the newest
    at = AppTest.from_file(str(APP), default_timeout=30)
    at.session_state["api_client"] = api(
        routes(**{"/companies": httpx.Response(200, json=COMPANIES)})
    )
    at.session_state["results_dir"] = str(tmp_path)
    at.run()
    assert not at.exception
    text = " ".join(m.value for m in at.markdown)
    assert (
        "aaa1111 hybrid  ->  bbb2222 hybrid" in text
        and "- q001 (factual): hit@5 1.00 -> 0.00" in text
    )


def test_evaluation_tab_asks_for_a_first_run_when_there_are_none(tmp_path: Path) -> None:
    at = AppTest.from_file(str(APP), default_timeout=30)
    at.session_state["api_client"] = api(
        routes(**{"/companies": httpx.Response(200, json=COMPANIES)})
    )
    at.session_state["results_dir"] = str(tmp_path)
    at.run()
    assert any("make eval" in i.value for i in at.info)


def test_client_compare_posts_two_tickers_and_an_aspect() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/compare"
        assert json.loads(request.content) == {"tickers": ["WMT", "COST"], "aspect": "sales"}
        return httpx.Response(
            200, json={"summary": "s", "per_company": {}}, headers={"X-Cost-USD": "0.002000"}
        )

    result = api(handler).compare(["WMT", "COST"], "sales")
    assert result.cost_usd == 0.002 and result.body["summary"] == "s"
