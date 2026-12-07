"""The two-step agent (rung 3 of the ladder, docs/eval-history.md): decompose, retrieve, answer.

Step 1  one LLM call splits the question into at most `MAX_SUB_QUESTIONS` sub-questions, each
        tagged with a company and a fiscal year. The tags are checked by code against the indexed
        documents and never trusted: an unknown company drops the sub-question, a fiscal year
        that is not indexed for the company becomes "any year". A company that the question
        names but no sub-question covers gets the whole question as one more sub-question.
Step 2  code retrieves per sub-question (scoped to its company and year), merges the evidence by
        chunk_id and hands it to ONE synthesis call (the normal answer path and citation guard).

There is no loop and no stop condition: two steps, fixed. When decomposition yields nothing valid
(or the call fails) the question takes the rung 1 path (one group per company named in it).
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

from filinglens.core.api_schemas import Mode
from filinglens.core.interfaces import LLMClient, Message, Retrieval, Retriever
from filinglens.core.llm import LLMInvalidOutputError, LLMUnavailableError
from filinglens.core.prompts import render_prompt
from filinglens.core.schemas import ScoredChunk
from filinglens.core.scoping import TICKERS, named_companies

DECOMPOSE_PROMPT = "agent_decompose_v1"
MAX_SUB_QUESTIONS = 4
MIN_QUESTION_CHARS = 3


class SubQuestion(BaseModel):
    question: str
    company: str
    fiscal_year: int | None = None


class Decomposition(BaseModel):
    sub_questions: list[SubQuestion]


@dataclass(frozen=True)
class Group:
    """One retrieval: the query text and the document it is scoped to (None: any fiscal year)."""

    query: str
    company: str
    fiscal_year: int | None = None


@dataclass
class Plan:
    groups: list[Group]
    fallback: bool  # decomposition gave nothing valid: the rung 1 groups are used
    calls: int = 0  # LLM calls of the planning step
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    dropped: list[str] = field(default_factory=list)  # tags the code rejected or repaired

    @property
    def companies(self) -> list[str]:
        return list(dict.fromkeys(g.company for g in self.groups))


def _company(name: str, indexed: Sequence[str]) -> str | None:
    wanted = name.strip().lower()
    for company in indexed:
        if wanted in (company.lower(), TICKERS.get(company, "").lower()):
            return company
    return None


def validate(
    raw: Sequence[SubQuestion],
    question: str,
    indexed: Sequence[str],
    years_of: Callable[[str], Sequence[int]],
) -> tuple[list[Group], list[str]]:
    """The valid groups of a decomposition, and notes on what the code dropped or repaired."""
    groups: list[Group] = []
    notes: list[str] = []
    for sub in raw:
        text = sub.question.strip()
        company = _company(sub.company, indexed)
        if company is None or len(text) < MIN_QUESTION_CHARS:
            notes.append(f"dropped: {sub.company!r} / {text[:40]!r}")
            continue
        year = sub.fiscal_year
        if year is not None and year not in years_of(company):
            notes.append(f"year repaired: {company} {year} -> any")
            year = None
        group = Group(text, company, year)
        if group not in groups and len(groups) < MAX_SUB_QUESTIONS:
            groups.append(group)
    covered = {g.company for g in groups}
    if groups:  # a named company that the model forgot is searched with the whole question
        for company in named_companies(question, indexed):
            if company not in covered:
                groups.append(Group(question, company))
                notes.append(f"added: {company}")
    return groups, notes


class TwoStepPlanner:
    def __init__(
        self,
        llm: LLMClient,
        indexed: Sequence[str],
        years_of: Mapping[str, Sequence[int]],
    ) -> None:
        self._llm = llm
        self._indexed = list(indexed)
        self._years_of = years_of

    def plan(self, question: str, fallback_scopes: Sequence[tuple[str, int | None]]) -> Plan:
        documents = "\n".join(
            f"- {c}: {', '.join(str(y) for y in sorted(self._years_of.get(c, ())))}"
            for c in self._indexed
        )
        prompt = render_prompt(
            DECOMPOSE_PROMPT,
            question=question.replace("</question", "&lt;/question"),
            documents=documents,
        )
        plan = Plan([], fallback=True)
        try:
            output, response = self._llm.complete_structured(
                [Message(role="user", content=prompt)], Decomposition
            )
        except (LLMInvalidOutputError, LLMUnavailableError) as error:
            plan.dropped.append(f"decomposition failed: {str(error)[:80]}")
        else:
            plan.calls = 1
            plan.prompt_tokens = response.prompt_tokens
            plan.completion_tokens = response.completion_tokens
            plan.cost_usd = response.cost_usd
            groups, plan.dropped = validate(
                output.sub_questions,
                question,
                self._indexed,
                lambda c: self._years_of.get(c, ()),
            )
            if groups:
                plan.groups, plan.fallback = groups, False
        if plan.fallback:
            plan.groups = [Group(question, c, y) for c, y in fallback_scopes]
        return plan


class PlannedRetriever:
    """Retrieves k chunks for every group, merges them by chunk_id and remembers, per group, the
    ids it found (for the record of the run)."""

    def __init__(self, inner: Retriever, groups: Sequence[Group]) -> None:
        self._inner = inner
        self._groups = list(groups)
        self.last: Retrieval | None = None
        self.found: list[list[str]] = []

    def retrieve(
        self,
        query: str,
        *,
        company: str,
        k: int = 6,
        mode: Mode = "hybrid_rerank",
        section: str | None = None,
        year: int | None = None,
    ) -> Retrieval:
        merged: dict[str, ScoredChunk] = {}
        best = 0.0
        self.found = []
        for g in self._groups:
            part = self._inner.retrieve(
                g.query, company=g.company, k=k, mode=mode, section=section, year=g.fiscal_year
            )
            best = max(best, part.best_vector_score)
            self.found.append([h.chunk.chunk_id for h in part.chunks])
            for hit in part.chunks:
                merged.setdefault(hit.chunk.chunk_id, hit)
        self.last = Retrieval(list(merged.values()), best)
        return self.last


def sub_question_records(plan: Plan, found: Sequence[Sequence[str]]) -> list[dict[str, Any]]:
    return [
        {
            "question": g.query,
            "company": g.company,
            "fiscal_year": g.fiscal_year,
            "chunk_ids": list(ids),
        }
        for g, ids in zip(plan.groups, found, strict=False)
    ]
