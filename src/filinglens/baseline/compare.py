"""Comparison of two companies on one aspect (POST /compare), on the rung 1 retrieval.

Per company: one retrieval of the aspect (the per-company evidence budget `k`, any fiscal year,
the relevance gate on the best vector cosine). Then ONE synthesis call writes findings per company
and a summary from the evidence of both. Every finding goes through the citation guard against the
chunks of ITS OWN company (and that company's facts block), so a finding about Walmart that cites
a Costco chunk is dropped; the periods come from the chunks of the kept citations, never from the
model. The summary may contain no number that no cited chunk has; otherwise a plain sentence
replaces it.
"""

import time
from collections.abc import Callable, Sequence

import structlog
from pydantic import BaseModel, Field

from filinglens.baseline.report import FindingOut, to_finding
from filinglens.core.api_schemas import CompareResponse, Mode, RunMeta
from filinglens.core.guards import guard_findings, unsupported_numbers
from filinglens.core.interfaces import LLMClient, Message, Retriever
from filinglens.core.prompts import render_prompt
from filinglens.core.qa import _escape, facts_source, period_label, periods_of
from filinglens.core.schemas import Chunk, Finding, ScoredChunk
from filinglens.observability.tracing import Trace

log = structlog.get_logger()

COMPARE_PROMPT = "compare_v1"
MAX_FINDINGS_PER_COMPANY = 3


class CompanyOutput(BaseModel):
    company: str
    findings: list[FindingOut] = Field(default_factory=list)


class CompareOutput(BaseModel):
    companies: list[CompanyOutput]
    summary: str = ""


def _company_block(name: str, hits: Sequence[ScoredChunk], facts: str) -> str:
    documents = "\n".join(
        f'<document chunk_id="{h.chunk.chunk_id}" source="{h.chunk.source_label}" '
        f'period="{period_label(h.chunk)}">\n{_escape(h.chunk.text)}\n</document>'
        for h in hits
    )
    facts_part = f"<facts>\n{facts}\n</facts>\n" if facts else ""
    return f'<company name="{name}">\n{facts_part}{documents}\n</company>'


def _fallback_summary(aspect: str, per_company: dict[str, list[Finding]]) -> str:
    counts = "; ".join(f"{c}: {len(f)} findings" for c, f in per_company.items())
    return f"Comparison on '{aspect}' ({counts}). See the findings of each company below."


def build_comparison(
    companies: Sequence[str],
    aspect: str,
    *,
    retriever: Retriever,
    llm: LLMClient,
    mode: Mode = "hybrid_rerank",
    k: int = 6,
    min_relevance: float = 0.63,
    facts_of: Callable[[str], str] = lambda company: "",
    request_id: str = "",
    trace: Trace | None = None,
) -> CompareResponse:
    trace = trace or Trace.disabled()
    started = time.perf_counter()
    hits_of: dict[str, list[ScoredChunk]] = {}
    for company in companies:
        with trace.span("retrieval", company=company, mode=mode, k=k) as span:
            found = retriever.retrieve(aspect, company=company, k=k, mode=mode)
            enough = bool(found.chunks) and found.best_vector_score >= min_relevance
            hits_of[company] = found.chunks if enough else []
            span.set(
                chunk_ids=[h.chunk.chunk_id for h in hits_of[company]],
                best_vector_score=round(found.best_vector_score, 4),
                below_threshold=not enough,
            )
    per_company: dict[str, list[Finding]] = {c: [] for c in companies}
    meta_model, cost, dropped, model_citations = "", 0.0, 0, 0
    summary = ""
    cited: list[Chunk] = []
    if any(hits_of.values()):
        facts = {c: facts_of(c) for c in companies}
        prompt = render_prompt(
            COMPARE_PROMPT,
            aspect=aspect.replace("\n", " "),
            companies="\n\n".join(_company_block(c, hits_of[c], facts[c]) for c in companies),
        )
        with trace.span("synthesis", prompt_version=COMPARE_PROMPT) as span:
            output, response = llm.complete_structured(
                [Message(role="user", content=prompt)], CompareOutput
            )
            span.set(
                model=response.model,
                prompt_tokens=response.prompt_tokens,
                completion_tokens=response.completion_tokens,
                cost_usd=response.cost_usd,
            )
            if trace.debug:
                span.set(prompt=prompt)
        meta_model, cost = response.model, response.cost_usd
        by_name = {c.company.strip().lower(): c for c in output.companies}
        for company in companies:
            mine = by_name.get(company.lower())
            items = (mine.findings if mine else [])[:MAX_FINDINGS_PER_COMPANY]
            model_citations += sum(len(f.citations) for f in items)
            evidence = {h.chunk.chunk_id: h.chunk for h in hits_of[company]}
            year = max((h.chunk.year for h in hits_of[company]), default=0)
            extra = [src] if (src := facts_source(company, facts[company], year)) else []
            known = {**evidence, **{c.chunk_id: c for c in extra}}
            with trace.span("guard", company=company) as span:
                kept, lost = guard_findings(
                    [to_finding(f, known) for f in items], known, extra_sources=extra
                )
                span.set(
                    kept_findings=len(kept),
                    dropped_findings=lost,
                    kept_chunk_ids=sorted({c.chunk_id for f in kept for c in f.citations}),
                )
            per_company[company] = kept
            dropped += lost
            cited += [known[c.chunk_id] for f in kept for c in f.citations if c.chunk_id in known]
        candidate = output.summary.strip()
        if candidate and not unsupported_numbers(candidate, cited):
            summary = candidate
    if not summary:
        summary = _fallback_summary(aspect, per_company)
    return CompareResponse(
        aspect=aspect,
        per_company=per_company,
        summary=summary,
        periods=periods_of(cited),
        dropped_findings=dropped,
        meta=RunMeta(
            request_id=request_id,
            model=meta_model,
            prompt_version=COMPARE_PROMPT,
            mode=mode,
            cost_usd=cost,
            dropped_citations=0,
            latency_ms=int((time.perf_counter() - started) * 1000),
        ),
    )
