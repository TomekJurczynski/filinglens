"""Question answering over retrieved excerpts (no agent)."""

import time
from collections.abc import Sequence

from pydantic import BaseModel, Field

from filinglens.core.api_schemas import Mode, RunMeta
from filinglens.core.interfaces import LLMClient, Message, Retriever
from filinglens.core.prompts import render_prompt
from filinglens.core.schemas import Answer, Chunk, Citation, Period, ScoredChunk

PROMPT_VERSION = "qa_v1"
INSUFFICIENT = "The indexed filings do not contain enough evidence to answer this question."


class QACitation(BaseModel):
    chunk_id: str
    quote: str = Field(max_length=300)


class QAOutput(BaseModel):
    """What the model fills in. Periods and source labels are added by code, not by the model."""

    answer: str
    citations: list[QACitation]
    insufficient_evidence: bool


def period_label(chunk: Chunk) -> str:
    label = f"FY{chunk.year}"
    return f"{label}, ended {chunk.period_end.isoformat()}" if chunk.period_end else label


def _escape(text: str) -> str:
    """Keep excerpt text from closing or opening a <document> tag."""
    return text.replace("<document", "&lt;document").replace("</document", "&lt;/document")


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
    min_relevance: float = 0.30,
    request_id: str = "",
    prompt_version: str = PROMPT_VERSION,
) -> tuple[Answer, RunMeta]:
    started = time.perf_counter()
    retrieval = retriever.retrieve(question, company=company, k=k, mode=mode)
    hits = retrieval.chunks
    model = ""
    cost = 0.0
    # The threshold is on the cosine of the best vector hit (not on a fused or reranked score),
    # so the LLM is not called for questions the index clearly cannot answer.
    if not hits or retrieval.best_vector_score < min_relevance:
        answer = Answer(answer=INSUFFICIENT, citations=[], insufficient_evidence=True)
    else:
        prompt = render_prompt(
            prompt_version, question=question, company=company, documents=format_documents(hits)
        )
        output, response = llm.complete_structured([Message(role="user", content=prompt)], QAOutput)
        model, cost = response.model, response.cost_usd
        by_id = {h.chunk.chunk_id: h.chunk for h in hits}
        cited = [(by_id[c.chunk_id], c.quote) for c in output.citations if c.chunk_id in by_id]
        answer = Answer(
            answer=output.answer,
            citations=[
                Citation(chunk_id=c.chunk_id, source_label=c.source_label, quote=q)
                for c, q in cited
            ],
            insufficient_evidence=output.insufficient_evidence,
            periods=periods_of([c for c, _ in cited]),
        )
    meta = RunMeta(
        request_id=request_id,
        model=model,
        prompt_version=prompt_version,
        mode=mode,
        cost_usd=cost,
        latency_ms=int((time.perf_counter() - started) * 1000),
    )
    return answer, meta
