"""Data schemas shared by retrieval, agent, guard and API (docs/01-technical-spec.md, 8.1)."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

Severity = Literal["High", "Medium", "Low"]
DocType = Literal["10-K", "10-Q", "pdf", "other"]


class Period(BaseModel):
    """Fiscal period of a source. Filled by code from chunk metadata, never by the model."""

    company: str
    fiscal_year: int
    period_end: date | None = None


class Chunk(BaseModel):
    """A piece of a document with the metadata needed for citations and filtering."""

    chunk_id: str
    text: str
    company: str  # normalized name, e.g. "apple"
    ticker: str | None = None
    doc_id: str  # e.g. "aapl_10-K_2025"
    doc_type: DocType
    year: int  # fiscal year (dei:DocumentFiscalYearFocus for EDGAR HTML)
    period_end: date | None = None  # may be empty for uploaded PDFs
    location: str  # page number (PDF) or "section:paragraph" (HTML)
    page: int | None = None  # PDF only
    section: str | None = None  # e.g. "Item 1A"
    paragraph: int | None = None  # HTML only
    source_label: str  # "report.pdf, p. 23" | "aapl_10-K_2025, Item 1A, para 14"


class ScoredChunk(BaseModel):
    """A retrieval result: the chunk and the score of the stage that produced it."""

    chunk: Chunk
    score: float


class Citation(BaseModel):
    chunk_id: str
    source_label: str
    quote: str = Field(max_length=300)  # verbatim text, checked by the citation guard


class Finding(BaseModel):
    title: str = Field(min_length=5, max_length=120)
    severity: Severity
    explanation: str = Field(max_length=800)
    citations: list[Citation] = Field(min_length=1)


class Report(BaseModel):
    company: str
    executive_summary: str = Field(max_length=1500)
    risks: list[Finding]
    growth_opportunities: list[Finding]
    dropped_findings: int = 0  # how many findings the guard removed
    periods: list[Period] = Field(default_factory=list)  # filled by code, not by the model
    model: str
    prompt_version: str


class Answer(BaseModel):
    answer: str
    citations: list[Citation]
    insufficient_evidence: bool
    periods: list[Period] = Field(default_factory=list)  # filled by code, not by the model
