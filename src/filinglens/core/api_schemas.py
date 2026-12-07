"""Request and response schemas of the HTTP API (docs/03-getting-started.md, 6.2)."""

from typing import Literal

from pydantic import BaseModel, Field

from filinglens.core.schemas import Answer, Finding, Period, Report

Mode = Literal["vector", "hybrid", "hybrid_rerank"]
Form = Literal["10-K", "10-Q", "other"]


class ErrorBody(BaseModel):
    code: str
    message: str
    request_id: str


class ErrorResponse(BaseModel):
    error: ErrorBody


class CompanyInfo(BaseModel):
    ticker: str
    name: str
    documents: list[str]  # doc_id, e.g. "aapl_10-K_2025"
    chunks: int
    index_version: int


class IngestJob(BaseModel):
    job_id: str
    status: Literal["queued", "running", "done", "failed"]
    doc_id: str | None = None
    chunks: int | None = None
    error: str | None = None


class AskRequest(BaseModel):
    ticker: str
    question: str = Field(min_length=5, max_length=500)
    mode: Mode = "hybrid_rerank"
    use_agent: bool = False


class RunMeta(BaseModel):
    request_id: str
    model: str
    prompt_version: str
    mode: Mode
    cost_usd: float
    latency_ms: int
    dropped_citations: int = 0  # removed by the citation guard (a rise is a regression signal)
    steps: int | None = None  # only with the agent
    trace_url: str | None = None  # Langfuse link


class AskResponse(BaseModel):
    answer: Answer
    meta: RunMeta


class ReportRequest(BaseModel):
    ticker: str
    use_agent: bool = True
    areas: list[str] | None = None  # default: all areas


class ReportResponse(BaseModel):
    report: Report
    meta: RunMeta


class CompareRequest(BaseModel):
    tickers: list[str] = Field(min_length=2, max_length=2)
    aspect: str = Field(min_length=3, max_length=200)


class CompareResponse(BaseModel):
    aspect: str
    per_company: dict[str, list[Finding]]
    summary: str
    periods: list[Period] = Field(
        default_factory=list
    )  # filled by code, not by the model (ADR 0005)
    dropped_findings: int = 0  # how many findings the guard removed
    meta: RunMeta
