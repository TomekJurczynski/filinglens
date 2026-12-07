"""Baseline report: fixed queries over eight areas, one LLM call per area, guard on every claim.

No agent. For each area the first query is searched, the model writes findings for that area
from the retrieved excerpts and the XBRL facts, and every finding goes through the citation
guard (a finding without a valid citation, or with a number nobody can source, is dropped and
counted). The executive summary is written last, from the findings that survived, and may not
contain numbers (a number there would have no citation).
"""

import time
from collections.abc import Sequence

import structlog
from pydantic import BaseModel, Field

from filinglens.baseline.areas import Area
from filinglens.core.api_schemas import Mode, RunMeta
from filinglens.core.guards import guard_findings, unsupported_numbers
from filinglens.core.interfaces import LLMClient, Message, Retriever
from filinglens.core.llm import LLMInvalidOutputError, LLMUnavailableError
from filinglens.core.prompts import render_prompt
from filinglens.core.qa import QACitation, facts_source, format_documents, periods_of
from filinglens.core.schemas import Chunk, Citation, Finding, Report, ScoredChunk, Severity
from filinglens.observability.tracing import Trace

log = structlog.get_logger()

REPORT_PROMPT = "report_v1"
SUMMARY_PROMPT = "report_summary_v1"


class FindingOut(BaseModel):
    """A finding as the model writes it: citations carry only chunk_id and quote."""

    title: str = Field(min_length=5, max_length=120)
    severity: Severity
    explanation: str = Field(max_length=800)
    citations: list[QACitation] = Field(min_length=1)


class AreaOutput(BaseModel):
    executive_summary: str = ""
    risks: list[FindingOut] = Field(default_factory=list)
    growth_opportunities: list[FindingOut] = Field(default_factory=list)


class SummaryOutput(BaseModel):
    executive_summary: str = Field(max_length=1500)


def to_finding(item: FindingOut, evidence: dict[str, Chunk]) -> Finding:
    """The model's finding with source labels filled in by code; unknown ids get no label."""
    return Finding(
        title=item.title,
        severity=item.severity,
        explanation=item.explanation,
        citations=[
            Citation(
                chunk_id=c.chunk_id,
                source_label=evidence[c.chunk_id].source_label if c.chunk_id in evidence else "?",
                quote=c.quote,
            )
            for c in item.citations
        ],
    )


def _titles(areas: Sequence[Area]) -> str:
    return ", ".join(f"{a.id} ({a.title})" for a in areas) or "(none)"


def _summary_input(risks: Sequence[Finding], growth: Sequence[Finding]) -> str:
    lines = [f"[risk, {f.severity}] {f.title}: {f.explanation}" for f in risks]
    lines += [f"[growth, {f.severity}] {f.title}: {f.explanation}" for f in growth]
    return "\n".join(lines)


def build_report(
    company: str,
    *,
    areas: Sequence[Area],
    retriever: Retriever,
    llm: LLMClient,
    mode: Mode = "hybrid_rerank",
    k: int = 6,
    min_relevance: float = 0.63,
    facts: str = "",
    max_cost_usd: float = 0.20,
    request_id: str = "",
    trace: Trace | None = None,
) -> tuple[Report, RunMeta]:
    trace = trace or Trace.disabled()
    started = time.perf_counter()
    evidence: dict[str, Chunk] = {}
    risks: list[Finding] = []
    growth: list[Finding] = []
    cost = 0.0
    model = ""
    model_citations = 0
    dropped_findings = 0
    year = 0
    for area in areas:
        if cost >= max_cost_usd:
            log.warning("report_cost_cap", area=area.id, cost_usd=cost)
            break
        with trace.span("retrieval", area=area.id, mode=mode, k=k) as span:
            found = retriever.retrieve(area.queries[0], company=company, k=k, mode=mode)
            hits: list[ScoredChunk] = found.chunks
            span.set(
                chunk_ids=[h.chunk.chunk_id for h in hits],
                best_vector_score=round(found.best_vector_score, 4),
            )
        if not hits or found.best_vector_score < min_relevance:
            log.info("report_area_skipped", area=area.id, reason="thin evidence")
            continue
        evidence.update({h.chunk.chunk_id: h.chunk for h in hits})
        year = max(year, *(h.chunk.year for h in hits))
        prompt = render_prompt(
            REPORT_PROMPT,
            company=company,
            risk_areas=_titles([area] if area.risk else []),
            growth_areas=_titles([area] if area.growth else []),
            facts=facts or "(none)",
            documents=format_documents(hits),
        )
        try:
            with trace.span("synthesis", area=area.id, prompt_version=REPORT_PROMPT) as span:
                output, response = llm.complete_structured(
                    [Message(role="user", content=prompt)], AreaOutput
                )
                span.set(
                    model=response.model,
                    prompt_tokens=response.prompt_tokens,
                    completion_tokens=response.completion_tokens,
                    cost_usd=response.cost_usd,
                )
                if trace.debug:
                    span.set(prompt=prompt)
        except (LLMUnavailableError, LLMInvalidOutputError) as error:
            log.warning("report_area_failed", area=area.id, error=str(error))
            continue
        cost += response.cost_usd
        model = response.model
        model_citations += sum(len(f.citations) for f in output.risks + output.growth_opportunities)
        extra = [src] if (src := facts_source(company, facts, year)) else []
        known = {**evidence, **{c.chunk_id: c for c in extra}}  # facts can be cited (ADR 0007)
        with trace.span("guard", area=area.id) as span:
            new_risks, lost_r = guard_findings(
                [to_finding(f, known) for f in output.risks], known, extra_sources=extra
            )
            new_growth, lost_g = guard_findings(
                [to_finding(f, known) for f in output.growth_opportunities],
                known,
                extra_sources=extra,
            )
            span.set(
                kept_findings=len(new_risks) + len(new_growth),
                dropped_findings=lost_r + lost_g,
                kept_chunk_ids=sorted(
                    {c.chunk_id for f in new_risks + new_growth for c in f.citations}
                ),
            )
        risks += new_risks
        growth += new_growth
        dropped_findings += lost_r + lost_g
    kept_citations = sum(len(f.citations) for f in risks + growth)
    facts_chunk = facts_source(company, facts, year)
    evidence = {**evidence, **({facts_chunk.chunk_id: facts_chunk} if facts_chunk else {})}
    with trace.span("summary") as span:
        summary = _executive_summary(company, risks, growth, evidence, llm)
        span.set(cost_usd=summary[1])
    cost += summary[1]
    report = Report(
        company=company,
        executive_summary=summary[0],
        risks=risks,
        growth_opportunities=growth,
        dropped_findings=dropped_findings,
        periods=periods_of([evidence[c.chunk_id] for f in risks + growth for c in f.citations]),
        model=model,
        prompt_version=REPORT_PROMPT,
    )
    meta = RunMeta(
        request_id=request_id,
        model=model,
        prompt_version=REPORT_PROMPT,
        mode=mode,
        cost_usd=cost,
        dropped_citations=max(model_citations - kept_citations, 0),
        latency_ms=int((time.perf_counter() - started) * 1000),
    )
    return report, meta


def _executive_summary(
    company: str,
    risks: Sequence[Finding],
    growth: Sequence[Finding],
    evidence: dict[str, Chunk],
    llm: LLMClient,
) -> tuple[str, float]:
    """Written from the kept findings; a summary with a number falls back to a plain sentence."""
    fallback = (
        f"{company}: {len(risks)} risk findings and {len(growth)} growth findings were "
        "found in the indexed filings; see the details below."
    )
    if not risks and not growth:
        return fallback, 0.0
    prompt = render_prompt(SUMMARY_PROMPT, company=company, findings=_summary_input(risks, growth))
    try:
        output, response = llm.complete_structured(
            [Message(role="user", content=prompt)], SummaryOutput
        )
    except (LLMUnavailableError, LLMInvalidOutputError):
        return fallback, 0.0
    cited = {c.chunk_id: evidence[c.chunk_id] for f in [*risks, *growth] for c in f.citations}
    if unsupported_numbers(output.executive_summary, list(cited.values())):
        return fallback, response.cost_usd
    return output.executive_summary, response.cost_usd
