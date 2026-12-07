import itertools
import json
from datetime import date
from pathlib import Path

import httpx
import pytest
import respx
from tenacity.wait import wait_none

from filinglens.ingestion.edgar import (
    SUBMISSIONS_URL,
    TICKERS_URL,
    EdgarClient,
    EdgarNotFoundError,
    EdgarUnavailableError,
    RateLimiter,
    parse_filings,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "edgar"
UA = "Test Client test@example.com"
SUBMISSIONS = SUBMISSIONS_URL.format(cik=320193)


def load(name: str) -> object:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class NoWait(RateLimiter):
    """A limiter that counts calls and never sleeps."""

    def __init__(self) -> None:
        super().__init__(1000)
        self.calls = 0

    def wait(self) -> None:
        self.calls += 1


def make(tmp_path: Path, **kwargs: object) -> EdgarClient:
    kwargs.setdefault("limiter", NoWait())
    return EdgarClient(UA, tmp_path / "cache", wait=wait_none(), **kwargs)  # type: ignore[arg-type]


# --- rate limiter -----------------------------------------------------------------------


def test_limiter_never_allows_more_than_rps_calls_in_a_second() -> None:
    now = [0.0]
    stamps: list[float] = []

    def sleep(seconds: float) -> None:
        now[0] += seconds

    limiter = RateLimiter(8, clock=lambda: now[0], sleep=sleep)
    for _ in range(40):
        limiter.wait()
        stamps.append(now[0])
    assert all(b - a >= 1 / 8 - 1e-9 for a, b in itertools.pairwise(stamps))
    # any 9 consecutive calls span at least one second: at most 8 per second
    assert all(stamps[i + 8] - stamps[i] >= 1.0 - 1e-9 for i in range(len(stamps) - 8))


def test_limiter_does_not_sleep_when_calls_are_far_apart() -> None:
    now = [0.0]
    slept: list[float] = []
    limiter = RateLimiter(2, clock=lambda: now[0], sleep=slept.append)
    limiter.wait()
    now[0] = 10.0
    limiter.wait()
    assert slept == []


def test_limiter_rejects_a_non_positive_rate() -> None:
    with pytest.raises(ValueError):
        RateLimiter(0)


# --- tickers and filings ----------------------------------------------------------------


@respx.mock
def test_ticker_resolves_to_cik_case_insensitively(tmp_path: Path) -> None:
    route = respx.get(TICKERS_URL).respond(json=load("company_tickers.json"))
    client = make(tmp_path)
    assert client.resolve_cik("aapl") == 320193
    assert client.resolve_cik("WMT") == 104169
    assert route.call_count == 1  # the second lookup came from the disk cache


@respx.mock
def test_unknown_ticker_is_not_found(tmp_path: Path) -> None:
    respx.get(TICKERS_URL).respond(json=load("company_tickers.json"))
    with pytest.raises(EdgarNotFoundError, match="nope"):
        make(tmp_path).resolve_cik("nope")


@respx.mock
def test_only_the_asked_form_is_listed_newest_first_with_a_report_url(tmp_path: Path) -> None:
    respx.get(SUBMISSIONS).respond(json=load("submissions_aapl.json"))
    filings = make(tmp_path).list_filings(320193, "10-K")
    assert [f.report_date for f in filings] == [
        date(2026, 9, 26),
        date(2025, 9, 27),
        date(2024, 9, 28),
    ]
    assert {f.form for f in filings} == {"10-K"}
    newest = filings[0]
    assert newest.url == (
        "https://www.sec.gov/Archives/edgar/data/320193/000032019326000026/aapl-20260926.htm"
    )
    assert newest.is_inline_xbrl and newest.filing_date == date(2026, 11, 3)


def test_parse_filings_handles_other_forms_and_empty_dates() -> None:
    data = load("submissions_aapl.json")
    assert len(parse_filings(320193, data, "10-Q")) == 2  # type: ignore[arg-type]
    assert parse_filings(320193, data, "20-F") == []  # type: ignore[arg-type]


# --- every request: user agent, limiter, retries, cache --------------------------------


@respx.mock
def test_every_request_carries_the_user_agent_and_passes_the_limiter(tmp_path: Path) -> None:
    tickers = respx.get(TICKERS_URL).respond(json=load("company_tickers.json"))
    subs = respx.get(SUBMISSIONS).respond(json=load("submissions_aapl.json"))
    limiter = NoWait()
    client = make(tmp_path, limiter=limiter)
    client.list_filings(client.resolve_cik("AAPL"))
    for route in (tickers, subs):
        assert route.calls.last.request.headers["user-agent"] == UA
    assert limiter.calls == 2  # one wait per request


@respx.mock
def test_a_retried_request_waits_for_the_limiter_again(tmp_path: Path) -> None:
    respx.get(TICKERS_URL).mock(
        side_effect=[httpx.Response(429), httpx.Response(503), httpx.Response(200, json={})]
    )
    limiter = NoWait()
    with pytest.raises(EdgarNotFoundError):
        make(tmp_path, limiter=limiter).resolve_cik("AAPL")
    assert limiter.calls == 3


@respx.mock
def test_rate_limit_and_server_errors_are_retried(tmp_path: Path) -> None:
    respx.get(TICKERS_URL).mock(
        side_effect=[
            httpx.Response(429),
            httpx.ConnectTimeout("slow"),
            httpx.Response(200, json=load("company_tickers.json")),
        ]
    )
    assert make(tmp_path).resolve_cik("COST") > 0


@respx.mock
def test_gives_up_after_the_attempts_with_unavailable(tmp_path: Path) -> None:
    route = respx.get(TICKERS_URL).respond(503)
    with pytest.raises(EdgarUnavailableError, match="4 attempts"):
        make(tmp_path).resolve_cik("AAPL")
    assert route.call_count == 4


@respx.mock
def test_a_missing_page_is_not_retried(tmp_path: Path) -> None:
    route = respx.get(SUBMISSIONS).respond(404)
    with pytest.raises(EdgarNotFoundError):
        make(tmp_path).list_filings(320193)
    assert route.call_count == 1


@respx.mock
def test_a_refused_request_says_to_check_the_user_agent(tmp_path: Path) -> None:
    route = respx.get(TICKERS_URL).respond(403)
    with pytest.raises(EdgarUnavailableError, match="SEC_USER_AGENT"):
        make(tmp_path).resolve_cik("AAPL")
    assert route.call_count == 1


@respx.mock
def test_a_stale_cache_file_is_fetched_again(tmp_path: Path) -> None:
    route = respx.get(SUBMISSIONS).respond(json=load("submissions_aapl.json"))
    clock = [1_000_000.0]
    client = make(tmp_path, now=lambda: clock[0])
    client.list_filings(320193)
    cached = next((tmp_path / "cache").glob("*.json"))
    import os

    os.utime(cached, (clock[0], clock[0]))
    client.list_filings(320193)
    assert route.call_count == 1  # fresh
    clock[0] += 7 * 3600  # older than the six hours of submissions
    client.list_filings(320193)
    assert route.call_count == 2


@respx.mock
def test_a_filing_document_is_downloaded_once_and_then_read_from_disk(tmp_path: Path) -> None:
    client = make(tmp_path)
    respx.get(SUBMISSIONS).respond(json=load("submissions_aapl.json"))
    newest = client.list_filings(320193)[0]
    route = respx.get(newest.url).respond(text="<html>10-K body</html>")
    assert client.get_filing_html(newest) == "<html>10-K body</html>"
    assert client.get_filing_html(newest) == "<html>10-K body</html>"
    assert route.call_count == 1 and "User-Agent" in route.calls[0].request.headers
