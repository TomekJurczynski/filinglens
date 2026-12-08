"""Question answering over retrieved excerpts (no agent)."""

import re
import time
from collections.abc import Sequence

import structlog
from pydantic import BaseModel, field_validator

from filinglens.core.api_schemas import Mode, RunMeta
from filinglens.core.guards import verify_text
from filinglens.core.interfaces import LLMClient, Message, Retriever
from filinglens.core.prompts import render_prompt
from filinglens.core.schemas import Answer, Chunk, Citation, Period, ScoredChunk
from filinglens.observability.tracing import Trace

log = structlog.get_logger()

PROMPT_VERSION = "qa_v1"
INSUFFICIENT = "The indexed filings do not contain enough evidence to answer this question."


MAX_QUOTE_CHARS = 300


class QACitation(BaseModel):
    chunk_id: str
    quote: str

    @field_validator("quote")
    @classmethod
    def _cut_long_quote(cls, value: str) -> str:
        """A model that copies a longer passage than asked is not an invalid answer: its first
        300 characters are still a verbatim quote, and the citation guard checks them."""
        return value[:MAX_QUOTE_CHARS]


class QAOutput(BaseModel):
    """What the model fills in. Periods and source labels are added by code, not by the model."""

    answer: str
    citations: list[QACitation]
    insufficient_evidence: bool


def period_label(chunk: Chunk) -> str:
    label = f"FY{chunk.year}"
    return f"{label}, ended {chunk.period_end.isoformat()}" if chunk.period_end else label


FACTS_CHUNK_ID = "facts"


_BLOCK_TAG = re.compile(r"<(\s*/?\s*(?:document|facts|company)\b)", re.IGNORECASE)


def facts_source(company: str, text: str, year: int) -> Chunk | None:
    """The <facts> block as a pseudo-chunk: the guard accepts numbers that occur in it."""
    if not text:
        return None
    return Chunk(
        chunk_id=FACTS_CHUNK_ID,
        text=text,
        company=company,
        doc_id="facts",
        doc_type="10-K",
        year=year,
        location="facts",
        source_label="XBRL facts",
    )


def _escape(text: str) -> str:
    """Keep excerpt text from opening or closing a prompt block (document, facts, company), so
    that a hostile file cannot end its own block or forge another one."""
    return _BLOCK_TAG.sub(r"&lt;\1", text)


def format_documents(hits: Sequence[ScoredChunk]) -> str:
    return "\n".join(
        f'<document chunk_id="{h.chunk.chunk_id}" source="{h.chunk.source_label}" '
        f'period="{period_label(h.chunk)}">\n{_escape(h.chunk.text)}\n</document>'
        for h in hits
    )


def periods_of(chunks: Sequence[Chunk]) -> list[Period]:
    """Fiscal periods of the cited sources, filled by code from chunk metadata."""
    seen: dict[tuple[str, int], Period] = {}
    for c in chunks:
        if c.chunk_id == FACTS_CHUNK_ID:
            continue  # the facts block has no period of its own
        seen.setdefault(
            (c.company, c.year),
            Period(company=c.company, fiscal_year=c.year, period_end=c.period_end),
        )
    return list(seen.values())


def answer_question(
    question: str,
    *,
    company: str,
    retriever: Retriever,
    llm: LLMClient,
    mode: Mode = "vector",
    k: int = 6,
    min_relevance: float = 0.63,
    request_id: str = "",
    prompt_version: str | None = None,
    facts: str = "",
    trace: Trace | None = None,
) -> tuple[Answer, RunMeta]:
    """`facts` is the <facts> text of the company (ingestion.facts.facts_text); with it the prompt
    is qa_v2 and numbers from the facts need no citation."""
    prompt_version = prompt_version or ("qa_v2" if facts else PROMPT_VERSION)
    trace = trace or Trace.disabled()
    started = time.perf_counter()
    with trace.span("retrieval", mode=mode, k=k) as span:
        retrieval = retriever.retrieve(question, company=company, k=k, mode=mode)
        hits = retrieval.chunks
        span.set(
            chunk_ids=[h.chunk.chunk_id for h in hits],
            best_vector_score=round(retrieval.best_vector_score, 4),
        )
    model = ""
    cost = 0.0
    dropped = 0
    # The threshold is on the cosine of the best vector hit (not on a fused or reranked score),
    # so the LLM is not called for questions the index clearly cannot answer.
    if not hits or retrieval.best_vector_score < min_relevance:
        answer = Answer(answer=INSUFFICIENT, citations=[], insufficient_evidence=True)
        with trace.span("guard") as span:
            span.set(outcome="relevance_gate", threshold=min_relevance)
    else:
        prompt = render_prompt(
            prompt_version,
            question=question,
            company=company,
            documents=format_documents(hits),
            facts=facts or "(none)",
        )
        with trace.span("synthesis", prompt_version=prompt_version) as span:
            output, response = llm.complete_structured(
                [Message(role="user", content=prompt)], QAOutput
            )
            span.set(
                model=response.model,
                prompt_tokens=response.prompt_tokens,
                completion_tokens=response.completion_tokens,
                cost_usd=response.cost_usd,
            )
            if trace.debug:
                span.set(prompt=prompt, output=output.model_dump())
        model, cost = response.model, response.cost_usd
        year = max((h.chunk.year for h in hits), default=0)
        extra = [src] if (src := facts_source(company, facts, year)) else []
        # the facts block can be cited (ADR 0007), so it is a source like any chunk
        evidence = {h.chunk.chunk_id: h.chunk for h in hits} | {c.chunk_id: c for c in extra}
        with trace.span("guard") as span:
            result = verify_text(output.answer, output.citations, evidence, extra, question)
            span.set(
                kept=[c.chunk_id for c in result.kept],
                dropped=[d.reason.value for d in result.dropped],
                unsupported_numbers=len(result.unsupported_numbers),
                outcome=(
                    ("refused_by_model" if output.insufficient_evidence else "answered")
                    if result.ok
                    else "replaced_by_guard"
                ),
            )
        dropped = len(result.dropped)
        for item in result.dropped:
            log.info("citation_dropped", chunk_id=item.chunk_id, reason=item.reason.value)
        if result.unsupported_numbers:
            log.info("answer_numbers_unsupported", numbers=result.unsupported_numbers)
        if result.ok:
            # a refusal in the model's own words passes the same guard (ADR 0007): it keeps its
            # text only when it has a valid citation and no unsourced number
            answer = Answer(
                answer=output.answer,
                citations=[
                    Citation(
                        chunk_id=c.chunk_id,
                        source_label=evidence[c.chunk_id].source_label,
                        quote=c.quote,
                    )
                    for c in result.kept
                ],
                insufficient_evidence=output.insufficient_evidence,
                periods=periods_of([evidence[c.chunk_id] for c in result.kept]),
            )
        else:  # no valid citation, or a number nobody can source: the claim does not stand
            answer = Answer(answer=INSUFFICIENT, citations=[], insufficient_evidence=True)
    meta = RunMeta(
        request_id=request_id,
        model=model,
        prompt_version=prompt_version,
        mode=mode,
        cost_usd=cost,
        dropped_citations=dropped,
        latency_ms=int((time.perf_counter() - started) * 1000),
    )
    return answer, meta
