"""Client for SEC EDGAR: ticker to CIK, list of filings, and company facts (docs/edgar-notes.md).

Every request carries the `User-Agent` from `SEC_USER_AGENT`, goes through one rate limiter
(below SEC's limit of 10 requests per second) and is cached on disk. JSON answers are kept as
files named after a hash of the URL, so a rerun of the same work costs no request.
"""

import hashlib
import json
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import httpx
from tenacity import (
    RetryError,
    Retrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)
from tenacity.wait import wait_base

from filinglens.config import Settings

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
COMPANYFACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/{document}"

TICKERS_MAX_AGE_S = 7 * 24 * 3600  # the list of companies changes slowly
SUBMISSIONS_MAX_AGE_S = 6 * 3600  # a new filing may appear any day
FACTS_MAX_AGE_S = 24 * 3600


class EdgarError(Exception):
    """Base class of the EDGAR client errors."""


class EdgarNotFoundError(EdgarError):
    """SEC has nothing for this ticker or URL (API code `edgar_not_found`)."""


class EdgarUnavailableError(EdgarError):
    """SEC kept failing or refused the request (API code `edgar_unavailable`)."""


class _Transient(Exception):
    """A failure worth retrying: 429, 5xx, timeout or a dropped connection."""


class RateLimiter:
    """Allows at most `rps` calls per second by keeping at least 1/rps seconds between them.

    Thread-safe. `clock` and `sleep` are injectable so a test can check the spacing exactly.
    """

    def __init__(
        self,
        rps: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if rps <= 0:
            raise ValueError("rps must be positive")
        self._interval = 1.0 / rps
        self._clock = clock
        self._sleep = sleep
        self._next = 0.0
        self._lock = threading.Lock()

    def wait(self) -> None:
        with self._lock:
            now = self._clock()
            slot = max(now, self._next)
            self._next = slot + self._interval
        if slot > now:
            self._sleep(slot - now)


@dataclass(frozen=True)
class Filing:
    cik: int
    accession_number: str  # "0000320193-26-000026"
    form: str
    filing_date: date
    report_date: date | None  # end of the reporting period
    primary_document: str
    is_inline_xbrl: bool

    @property
    def url(self) -> str:
        return ARCHIVE_URL.format(
            cik=self.cik,
            accession=self.accession_number.replace("-", ""),
            document=self.primary_document,
        )


def _date(value: str) -> date | None:
    return date.fromisoformat(value) if value else None


def parse_filings(cik: int, submissions: dict[str, Any], form: str) -> list[Filing]:
    """Filings of one form from `filings.recent` (parallel arrays), newest first."""
    recent = submissions["filings"]["recent"]
    filings = [
        Filing(
            cik=cik,
            accession_number=recent["accessionNumber"][i],
            form=recent["form"][i],
            filing_date=date.fromisoformat(recent["filingDate"][i]),
            report_date=_date(recent["reportDate"][i]),
            primary_document=recent["primaryDocument"][i],
            is_inline_xbrl=bool(recent["isInlineXBRL"][i]),
        )
        for i in range(len(recent["form"]))
        if recent["form"][i] == form
    ]
    return sorted(filings, key=lambda f: f.filing_date, reverse=True)


class EdgarClient:
    def __init__(
        self,
        user_agent: str,
        cache_dir: Path,
        *,
        max_rps: float = 8,
        http: httpx.Client | None = None,
        limiter: RateLimiter | None = None,
        now: Callable[[], float] = time.time,
        max_attempts: int = 4,
        wait: wait_base | None = None,
        timeout_s: float = 30,
    ) -> None:
        self._cache_dir = cache_dir
        self._http = http or httpx.Client(timeout=timeout_s, follow_redirects=True)
        self._headers = {"User-Agent": user_agent, "Accept-Encoding": "gzip, deflate"}
        self._limiter = limiter or RateLimiter(max_rps)
        self._now = now
        self._max_attempts = max_attempts
        self._wait = wait if wait is not None else wait_exponential_jitter(initial=1, max=20)

    @classmethod
    def from_settings(cls, settings: Settings) -> "EdgarClient":
        return cls(
            settings.sec_user_agent,
            settings.edgar_cache_dir,
            max_rps=settings.sec_max_rps,
        )

    # --- transport ----------------------------------------------------------------------

    def _fetch(self, url: str, *, text: bool = False) -> Any:
        self._limiter.wait()  # every attempt, retries included, counts against the limit
        try:
            response = self._http.get(url, headers=self._headers)
        except (httpx.TimeoutException, httpx.TransportError) as error:
            raise _Transient(str(error)) from error
        status = response.status_code
        if status == 404:
            raise EdgarNotFoundError(f"SEC has nothing at {url}")
        if status == 429 or status >= 500:
            raise _Transient(f"SEC answered {status}")
        if status >= 400:
            raise EdgarUnavailableError(
                f"SEC refused the request ({status}); check SEC_USER_AGENT and the URL"
            )
        return response.text if text else response.json()

    def _get_json(self, url: str, max_age_s: float) -> Any:
        return self._cached(url, max_age_s, text=False)

    def _cached(self, url: str, max_age_s: float, *, text: bool) -> Any:
        suffix = ".html" if text else ".json"
        path = self._cache_dir / f"{hashlib.sha256(url.encode()).hexdigest()[:24]}{suffix}"
        if path.exists() and self._now() - path.stat().st_mtime < max_age_s:
            content = path.read_text(encoding="utf-8")
            return content if text else json.loads(content)
        retrying = Retrying(
            retry=retry_if_exception_type(_Transient),
            stop=stop_after_attempt(self._max_attempts),
            wait=self._wait,
            reraise=False,
        )
        try:
            data = retrying(self._fetch, url, text=text)
        except RetryError as error:
            raise EdgarUnavailableError(
                f"SEC did not answer after {self._max_attempts} attempts: {url}"
            ) from error
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(data if text else json.dumps(data), encoding="utf-8")
        os.replace(temporary, path)  # a reader never sees a half-written file
        return data

    # --- API ----------------------------------------------------------------------------

    def resolve_cik(self, ticker: str) -> int:
        """CIK of a ticker from SEC's company_tickers.json (cached for a week)."""
        wanted = ticker.strip().upper()
        for entry in self._get_json(TICKERS_URL, TICKERS_MAX_AGE_S).values():
            if entry["ticker"].upper() == wanted:
                return int(entry["cik_str"])
        raise EdgarNotFoundError(f"No company with ticker '{ticker}' in SEC's list")

    def list_filings(self, cik: int, form: str = "10-K") -> list[Filing]:
        """Filings of `form` of one company, newest first (the `recent` part of submissions)."""
        data = self._get_json(SUBMISSIONS_URL.format(cik=cik), SUBMISSIONS_MAX_AGE_S)
        return parse_filings(cik, data, form)

    def get_filing_html(self, filing: Filing) -> str:
        """The primary document of a filing. A filed document never changes, so it is cached
        for good."""
        text: str = self._cached(filing.url, float("inf"), text=True)
        return text

    def get_company_facts(self, cik: int) -> dict[str, Any]:
        """All XBRL facts of a company (about 4 MB, cached for a day)."""
        data: dict[str, Any] = self._get_json(COMPANYFACTS_URL.format(cik=cik), FACTS_MAX_AGE_S)
        return data
