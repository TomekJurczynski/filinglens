"""The tools of the agent (docs/01, section 7.1).

Rules that hold for every tool:
- Arguments are validated (pydantic); a bad argument is an answer to the agent, not a crash.
- A tool never raises: a failure comes back as `ToolResult(ok=False, error=...)` with a message
  that says what to try instead, so the agent can choose another call.
- Results are small: at most `MAX_CHUNKS` chunks of `MAX_CHUNK_CHARS` characters, so the context
  of the agent does not grow without bound.
- Tools only read (the one that indexes a filing says so in its description and changes only
  the index), and the same call gives the same result.

The description of a tool is part of the agent's prompt: it says when to use the tool, when not
to, and shows an example, the way one would brief a new analyst.
"""

import itertools
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

import structlog
from pydantic import BaseModel, Field, ValidationError, field_validator

from filinglens.core.interfaces import Retriever
from filinglens.core.schemas import ScoredChunk
from filinglens.ingestion.facts import (
    CHANGE_METRICS,
    METRICS,
    FactsStore,
    format_millions,
    percent_change,
)

log = structlog.get_logger()

MAX_CHUNKS = 6
MAX_CHUNK_CHARS = 900


# --- results ---------------------------------------------------------------------------------


class ToolChunk(BaseModel):
    """A chunk as the agent sees it: trimmed text, and the period it belongs to."""

    chunk_id: str
    source_label: str
    company: str
    fiscal_year: int
    period_end: str | None
    section: str | None
    doc_id: str
    paragraph: int | None = None
    page: int | None = None
    text: str
    score: float


class FactRow(BaseModel):
    metric: str
    fiscal_year: int
    period_end: str
    ok: bool
    value_usd_millions: str | None = None
    xbrl_tag: str | None = None
    source: str | None = None
    derived: bool = False
    note: str = ""


class ToolResult(BaseModel):
    ok: bool
    tool: str
    error: str | None = None
    chunks: list[ToolChunk] = Field(default_factory=list)
    facts: list[FactRow] = Field(default_factory=list)
    best_vector_score: float | None = None
    note: str = ""
    # for compare_companies: which company each chunk or fact belongs to is in the item itself
    companies: list[str] = Field(default_factory=list)

    @property
    def chunk_ids(self) -> list[str]:
        return [c.chunk_id for c in self.chunks]


def failure(tool: str, error: str) -> ToolResult:
    return ToolResult(ok=False, tool=tool, error=error)


def to_tool_chunk(hit: ScoredChunk) -> ToolChunk:
    c = hit.chunk
    return ToolChunk(
        chunk_id=c.chunk_id,
        source_label=c.source_label,
        company=c.company,
        fiscal_year=c.year,
        period_end=c.period_end.isoformat() if c.period_end else None,
        section=c.section,
        doc_id=c.doc_id,
        paragraph=c.paragraph,
        page=c.page,
        text=c.text[:MAX_CHUNK_CHARS],
        score=round(hit.score, 4),
    )


# --- the box the tools work with -------------------------------------------------------------


@dataclass
class ToolBox:
    """Everything the tools need, injected so tests use fakes and production the real objects."""

    retriever: Retriever
    companies: Callable[[], Sequence[str]]  # indexed company names, e.g. ["apple", "walmart"]
    tickers: Mapping[str, str]  # indexed company -> ticker, e.g. {"apple": "AAPL"}
    periods_of: Callable[[str], Sequence[tuple[int, date]]]  # fiscal years of a company
    facts: FactsStore | None = None
    search_mode: str = "hybrid"  # the loop is cheap; the last search may use hybrid_rerank
    ingest: Callable[[str, str, int | None], "IngestOutcome"] | None = None

    def company_of(self, name_or_ticker: str) -> str | None:
        wanted = name_or_ticker.strip().lower()
        for company in self.companies():
            if wanted in (company.lower(), self.tickers.get(company, "").lower()):
                return company
        return None

    def unknown_company(self, tool: str, given: str) -> ToolResult:
        known = ", ".join(self.companies()) or "none"
        return failure(
            tool,
            f"'{given}' is not an indexed company (indexed: {known}). Use one of these names or "
            "tickers, or call fetch_from_sec_edgar to index its 10-K first.",
        )


@dataclass(frozen=True)
class IngestOutcome:
    status: str  # "indexed" | "already_indexed"
    doc_id: str
    chunks: int


# --- tool definitions ------------------------------------------------------------------------


class Tool:
    """A named, validated, never-raising function with a description written as instructions."""

    name: str = ""
    description: str = ""
    args_model: type[BaseModel]

    def __init__(self, box: ToolBox) -> None:
        self.box = box

    def run(self, args: Any) -> ToolResult:  # pragma: no cover - overridden
        raise NotImplementedError

    def __call__(self, raw_args: Mapping[str, Any]) -> ToolResult:
        try:
            args = self.args_model.model_validate(dict(raw_args))
        except ValidationError as error:
            problems = "; ".join(
                f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in error.errors()
            )
            return failure(self.name, f"Invalid arguments ({problems}). See the tool description.")
        try:
            return self.run(args)
        except Exception as error:  # the agent must get an answer, whatever went wrong
            log.warning("tool_failed", tool=self.name, error=repr(error))
            return failure(self.name, f"The tool failed ({type(error).__name__}: {error}).")

    def spec(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "arguments": self.args_model.model_json_schema().get("properties", {}),
        }


class SearchArgs(BaseModel):
    company: str
    query: str = Field(min_length=3, max_length=300)
    section: str | None = None
    year: int | None = None
    k: int = Field(default=MAX_CHUNKS, ge=1, le=10)


class SearchFilings(Tool):
    name = "search_filings"
    description = (
        "Search the indexed 10-K text of ONE company and return the best passages with their "
        "chunk_id, source label and fiscal period. Use it for risks, strategy, legal "
        "proceedings, segments and any statement in the text. Do not use it for exact "
        "financial figures when get_financial_table has them. Write the query as the sentence "
        "you hope to find, not as a question. Optional: section ('Item 1A', 'Item 7') and "
        "year (fiscal year) narrow the search. Example: "
        '{"company": "walmart", "query": "tariffs raise the cost of imported merchandise", '
        '"section": "Item 1A", "year": 2026}.'
    )
    args_model = SearchArgs

    def run(self, args: SearchArgs) -> ToolResult:
        company = self.box.company_of(args.company)
        if company is None:
            return self.box.unknown_company(self.name, args.company)
        retrieval = self.box.retriever.retrieve(
            args.query,
            company=company,
            k=min(args.k, MAX_CHUNKS),
            mode=self.box.search_mode,  # type: ignore[arg-type]
            section=args.section,
            year=args.year,
        )
        note = ""
        if not retrieval.chunks and args.section:
            # a guessed section name often matches nothing: look in every section instead
            retrieval = self.box.retriever.retrieve(
                args.query,
                company=company,
                k=min(args.k, MAX_CHUNKS),
                mode=self.box.search_mode,  # type: ignore[arg-type]
                year=args.year,
            )
            note = f"Nothing in section '{args.section}'; searched all sections instead."
        chunks = [to_tool_chunk(h) for h in retrieval.chunks[:MAX_CHUNKS]]
        if not chunks:
            return ToolResult(
                ok=True,
                tool=self.name,
                best_vector_score=retrieval.best_vector_score,
                companies=[company],
                note=(note + " " if note else "")
                + "No passage found. Try other words, or drop the year filter (a fiscal year "
                "that is not indexed finds nothing).",
            )
        return ToolResult(
            ok=True,
            tool=self.name,
            chunks=chunks,
            best_vector_score=retrieval.best_vector_score,
            companies=[company],
            note=note,
        )


class FinancialTableArgs(BaseModel):
    ticker: str
    metrics: list[str] = Field(min_length=1, max_length=8)
    years: list[int] = Field(min_length=1, max_length=4)

    @field_validator("metrics")
    @classmethod
    def _known(cls, value: list[str]) -> list[str]:
        unknown = [m for m in value if m not in METRICS]
        if unknown:
            raise ValueError(f"unknown metric {unknown}; choose from {sorted(METRICS)}")
        return value


class GetFinancialTable(Tool):
    name = "get_financial_table"
    description = (
        "Exact financial figures from the company's XBRL data (SEC), for fiscal years, in USD "
        "millions, with the source filing. ALWAYS use this for revenue, operating income, net "
        "income, cash, long-term debt and capex: the numbers are never computed by you. The "
        "year-over-year change in percent is computed by code and marked derived. "
        f"Metrics: {', '.join(METRICS)}. Example: "
        '{"ticker": "WMT", "metrics": ["revenue", "operating_income"], "years": [2025, 2026]}. '
        "If a metric is missing the row says why; then search_filings may find it in the text."
    )
    args_model = FinancialTableArgs

    def run(self, args: FinancialTableArgs) -> ToolResult:
        company = self.box.company_of(args.ticker)
        if company is None:
            return self.box.unknown_company(self.name, args.ticker)
        store = self.box.facts
        cik = store.cik_of(company) if store else None
        if store is None or cik is None:
            return failure(
                self.name,
                f"No XBRL facts are loaded for {company}. Use search_filings for the figures "
                "in the text (run `filinglens load-facts` to load facts).",
            )
        periods = dict(self.box.periods_of(company))
        rows: list[FactRow] = []
        found: dict[tuple[str, int], Any] = {}
        for year in sorted(set(args.years)):
            end = periods.get(year)
            if end is None:
                known = ", ".join(str(y) for y in sorted(periods)) or "none"
                rows.append(
                    FactRow(
                        metric="*",
                        fiscal_year=year,
                        period_end="",
                        ok=False,
                        note=f"{company} has no indexed 10-K for fiscal year {year} "
                        f"(indexed: {known}).",
                    )
                )
                continue
            for metric in args.metrics:
                result = store.get_metric(cik, metric, end)
                if result.ok and result.fact is not None:
                    fact = result.fact
                    found[(metric, year)] = fact
                    rows.append(
                        FactRow(
                            metric=metric,
                            fiscal_year=year,
                            period_end=end.isoformat(),
                            ok=True,
                            value_usd_millions=format_millions(fact.value),
                            xbrl_tag=fact.tag,
                            source=f"10-K accession {fact.accession}, filed {fact.filed}",
                        )
                    )
                else:
                    rows.append(
                        FactRow(
                            metric=metric,
                            fiscal_year=year,
                            period_end=end.isoformat(),
                            ok=False,
                            note=result.reason,
                        )
                    )
        years = sorted(set(args.years))
        for older, newer in itertools.pairwise(years):
            for metric in args.metrics:
                if (
                    metric in CHANGE_METRICS
                    and (metric, older) in found
                    and (metric, newer) in found
                ):
                    change = percent_change(found[(metric, older)], found[(metric, newer)])
                    rows.append(
                        FactRow(
                            metric=f"{metric}_change_{older}_to_{newer}",
                            fiscal_year=newer,
                            period_end=periods[newer].isoformat(),
                            ok=change.ok,
                            value_usd_millions=change.display if change.ok else None,
                            derived=True,
                            note="percent, computed by code" if change.ok else change.reason,
                        )
                    )
        return ToolResult(ok=True, tool=self.name, facts=rows, companies=[company])


class CompareArgs(BaseModel):
    companies: list[str] = Field(min_length=2, max_length=2)
    aspect: str = Field(min_length=3, max_length=200)
    year: int | None = None


class CompareCompanies(Tool):
    name = "compare_companies"
    description = (
        "Evidence for TWO companies side by side on one aspect (for example 'share of sales "
        "outside the United States' or 'dependence on a single supplier'). Runs search_filings "
        "for each company (3 passages each) and, when the aspect names a financial metric, the "
        "XBRL figures too. Use it for 'which company is more exposed to X'. Do not use it for "
        "one company, or for more than two. Every passage carries its company and fiscal "
        'period: compare only matching periods. Example: {"companies": ["WMT", "COST"], '
        '"aspect": "geographic concentration of sales"}.'
    )
    args_model = CompareArgs

    def run(self, args: CompareArgs) -> ToolResult:
        names: list[str] = []
        for given in args.companies:
            company = self.box.company_of(given)
            if company is None:
                return self.box.unknown_company(self.name, given)
            names.append(company)
        if names[0] == names[1]:
            return failure(self.name, "Give two different companies.")
        chunks: list[ToolChunk] = []
        facts: list[FactRow] = []
        notes: list[str] = []
        search = SearchFilings(self.box)
        table = GetFinancialTable(self.box)
        wanted = [
            m
            for m, spec in METRICS.items()
            if m.replace("_", " ") in args.aspect.lower()
            or spec.description.lower() in args.aspect.lower()
        ]
        for company in names:
            found = search({"company": company, "query": args.aspect, "year": args.year, "k": 3})
            chunks.extend(found.chunks)
            if not found.ok:
                notes.append(f"{company}: {found.error}")
            if wanted:
                latest = max((y for y, _ in self.box.periods_of(company)), default=None)
                year = args.year or latest
                if year is not None:
                    figures = table({"ticker": company, "metrics": wanted[:4], "years": [year]})
                    facts.extend(figures.facts)
                    if not figures.ok:
                        notes.append(f"{company}: {figures.error}")
        return ToolResult(
            ok=bool(chunks or facts),
            tool=self.name,
            error=None
            if (chunks or facts)
            else "Nothing found for either company. " + " ".join(notes),
            chunks=chunks,
            facts=facts,
            companies=names,
            note=" ".join(notes),
        )


class FetchArgs(BaseModel):
    ticker: str = Field(min_length=1, max_length=10)
    form: str = "10-K"
    year: int | None = None


class FetchFromSecEdgar(Tool):
    name = "fetch_from_sec_edgar"
    description = (
        "Download a company's 10-K from SEC EDGAR and add it to the index, when search_filings "
        "or get_financial_table said that the company or fiscal year is not indexed. Slow and "
        "limited by SEC: use it at most once per company and year, never to 'refresh'. It only "
        "changes the index; afterwards search again. Example: "
        '{"ticker": "AAPL", "form": "10-K", "year": 2025}. Only the form 10-K is supported.'
    )
    args_model = FetchArgs

    def run(self, args: FetchArgs) -> ToolResult:
        if args.form.upper() != "10-K":
            return failure(self.name, "Only the form 10-K is supported.")
        if self.box.ingest is None:
            return failure(self.name, "Fetching from SEC EDGAR is not available in this run.")
        outcome = self.box.ingest(args.ticker.upper(), "10-K", args.year)
        return ToolResult(
            ok=True,
            tool=self.name,
            note=f"{outcome.status}: {outcome.doc_id} ({outcome.chunks} chunks). Search again.",
        )


def build_tools(box: ToolBox) -> dict[str, Tool]:
    return {
        t.name: t
        for t in (
            SearchFilings(box),
            GetFinancialTable(box),
            CompareCompanies(box),
            FetchFromSecEdgar(box),
        )
    }


def catalog(tools: Mapping[str, Tool]) -> str:
    """The tool list for the agent's prompt: name, description and arguments."""
    lines: list[str] = []
    for tool in tools.values():
        lines.append(f"### {tool.name}\n{tool.description}\nArguments: {tool.spec()['arguments']}")
    return "\n\n".join(lines)


__all__ = [
    "MAX_CHUNKS",
    "MAX_CHUNK_CHARS",
    "FactRow",
    "IngestOutcome",
    "Tool",
    "ToolBox",
    "ToolChunk",
    "ToolResult",
    "build_tools",
    "catalog",
]
