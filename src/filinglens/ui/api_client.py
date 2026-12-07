"""HTTP client of the UI. The UI talks to the API only; it never imports `filinglens.core`."""

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx


class ApiProblem(Exception):
    """An error answer of the API (or no answer at all), ready to show to a person."""

    def __init__(self, code: str, message: str, status: int = 0, request_id: str = "") -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.request_id = request_id


@dataclass(frozen=True)
class Answered:
    """The JSON of /ask plus the cost header."""

    body: dict[str, Any]
    cost_usd: float


class ApiClient:
    def __init__(
        self,
        base_url: str,
        api_key: str = "",
        *,
        timeout_s: float = 150.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        headers = {"X-API-Key": api_key} if api_key else {}
        self.base_url = base_url.rstrip("/")
        self._http = httpx.Client(
            base_url=self.base_url, headers=headers, timeout=timeout_s, transport=transport
        )

    def _send(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            response = self._http.request(method, path, **kwargs)
        except httpx.TimeoutException:
            raise ApiProblem("timeout", "The API did not answer in time.") from None
        except httpx.HTTPError:
            raise ApiProblem(
                "api_unreachable",
                f"Cannot reach the API at {self.base_url}. Start it with `make api`.",
            ) from None
        if response.is_success:
            return response
        try:
            error = response.json()["error"]
            raise ApiProblem(
                error["code"], error["message"], response.status_code, error.get("request_id", "")
            )
        except (ValueError, KeyError, TypeError):
            raise ApiProblem(
                "http_error", f"The API answered {response.status_code}.", response.status_code
            ) from None

    def companies(self) -> list[dict[str, Any]]:
        companies: list[dict[str, Any]] = self._send("GET", "/companies").json()
        return companies

    def ask(self, ticker: str, question: str, mode: str) -> Answered:
        response = self._send(
            "POST", "/ask", json={"ticker": ticker, "question": question, "mode": mode}
        )
        return Answered(response.json(), float(response.headers.get("X-Cost-USD", "0") or 0))

    def report(self, ticker: str) -> Answered:
        """The baseline report of a company (no agent); it can take a minute or more."""
        response = self._send(
            "POST", "/report", json={"ticker": ticker, "use_agent": False}, timeout=300
        )
        return Answered(response.json(), float(response.headers.get("X-Cost-USD", "0") or 0))

    def compare(self, tickers: list[str], aspect: str) -> Answered:
        """Two companies on one aspect (one synthesis call)."""
        response = self._send(
            "POST", "/compare", json={"tickers": tickers, "aspect": aspect}, timeout=300
        )
        return Answered(response.json(), float(response.headers.get("X-Cost-USD", "0") or 0))

    def upload(
        self, content: bytes, filename: str, media_type: str, ticker: str, form: str, year: int
    ) -> str:
        """Start an ingestion job and return its id."""
        response = self._send(
            "POST",
            "/ingest",
            files={"file": (filename, content, media_type)},
            data={"ticker": ticker, "form": form, "fiscal_year": str(year)},
        )
        return str(response.json()["job_id"])

    def chunk(self, chunk_id: str) -> dict[str, Any]:
        chunk: dict[str, Any] = self._send("GET", f"/chunks/{chunk_id}").json()
        return chunk

    def job(self, job_id: str) -> dict[str, Any]:
        job: dict[str, Any] = self._send("GET", f"/ingest/{job_id}").json()
        return job


def wait_for_job(
    client: ApiClient,
    job_id: str,
    *,
    timeout_s: float = 600.0,
    interval_s: float = 1.0,
    sleep: Callable[[float], None] = time.sleep,
    on_status: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Poll a job until it is done or failed (or the time is up)."""
    waited = 0.0
    while True:
        job = client.job(job_id)
        if on_status is not None:
            on_status(job)
        if job["status"] in ("done", "failed"):
            return job
        if waited >= timeout_s:
            raise ApiProblem(
                "timeout", f"Job {job_id} is still {job['status']} after {timeout_s:.0f} s."
            )
        sleep(interval_s)
        waited += interval_s
