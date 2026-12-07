"""LLM judges and the two metrics that need no judge (docs/01, section 9.2).

faithfulness      share of the answer's factual claims that the retrieved evidence supports
correctness       0 / 0.5 / 1 against the reference answer
refusal accuracy  the system refused exactly when the question is not answerable (no LLM)
citation validity share of the model's citations that passed the citation guard (no LLM)

The judge model must come from another family than the generator and is called without
temperature (see LiteLLMClient.judge_from_settings). Judge prompts are versioned files.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from filinglens.core.interfaces import LLMClient, Message
from filinglens.core.prompts import render_prompt

FAITHFULNESS_PROMPT = "judge_faithfulness_v3"
CORRECTNESS_PROMPT = "judge_correctness_v2"
ALLOWED_SCORES = (0.0, 0.5, 1.0)


class Claim(BaseModel):
    claim: str
    kind: Literal["factual", "interpretation"] = "factual"
    supported: bool
    beyond_evidence: bool = False  # interpretations only: the evaluation is not in the evidence


class FaithfulnessVerdict(BaseModel):
    claims: list[Claim]


class CorrectnessVerdict(BaseModel):
    rationale: str = ""
    score: float = Field(description="0, 0.5 or 1")

    @field_validator("score")
    @classmethod
    def _allowed(cls, value: float) -> float:
        if value not in ALLOWED_SCORES:
            raise ValueError(f"score must be 0, 0.5 or 1, got {value}")
        return value


@dataclass(frozen=True)
class Judged:
    """A judge score (None when it does not apply) with the verdict text and the cost."""

    score: float | None
    detail: str
    cost_usd: float
    interpretations: int = 0  # faithfulness only: interpretations beyond the evidence (reported)


def _clean(text: str) -> str:
    """Keep model output from closing the tag it is placed in."""
    for tag in (
        "answer",
        "question",
        "reference",
        "document",
        "cited_chunks",
        "other_retrieved_chunks",
        "facts",
    ):
        text = text.replace(f"</{tag}", f"&lt;/{tag}").replace(f"<{tag}", f"&lt;{tag}")
    return text


def _chunk_block(rows: Sequence[Mapping[str, Any]]) -> str:
    return "\n\n".join(f"[{r['label']}]\n{_clean(r['text'])}" for r in rows) or "(none)"


def judge_faithfulness(
    llm: LLMClient,
    *,
    question: str,
    answer: str,
    evidence: Sequence[Mapping[str, Any]],
    facts: str = "",
) -> Judged:
    """Does `answer` stay within its evidence? `evidence` holds every chunk retrieved for the
    question as {"label", "text", "cited"}; the full text of the cited ones is shown first.

    Factual claims (numbers, names, dates, legal status, events, scope, absences) must be backed
    by the evidence. Interpretations that only restate the direction of backed facts do not count
    as claims; they are reported in `Judged.interpretations` (those beyond the evidence). An
    interpretation is unfaithful only when it adds a fact or reverses the evidence.

    The score is the share of supported claims. The binary label ("faithful") is `score == 1.0`:
    no unsupported factual claim. Facts with no evidence at all score 0."""
    prompt = render_prompt(
        FAITHFULNESS_PROMPT,
        question=_clean(question),
        answer=_clean(answer),
        cited=_chunk_block([r for r in evidence if r.get("cited")]),
        others=_chunk_block([r for r in evidence if not r.get("cited")]),
        facts=_clean(facts) or "(none)",
    )
    verdict, response = llm.complete_structured(
        [Message(role="user", content=prompt)], FaithfulnessVerdict
    )
    counted = [c for c in verdict.claims if c.kind == "factual" or not c.supported]
    beyond = sum(1 for c in verdict.claims if c.kind == "interpretation" and c.beyond_evidence)
    if not counted:
        return Judged(None, "no factual claims", response.cost_usd, beyond)
    if not evidence and not facts:
        claims = "; ".join(c.claim for c in counted)
        return Judged(0.0, f"factual claims without any evidence: {claims}", response.cost_usd)
    unsupported = [c.claim for c in counted if not c.supported]
    score = 1 - len(unsupported) / len(counted)
    detail = "; ".join(unsupported) if unsupported else "all claims supported"
    return Judged(score, detail, response.cost_usd, beyond)


def judge_correctness(llm: LLMClient, *, question: str, reference: str, answer: str) -> Judged:
    prompt = render_prompt(
        CORRECTNESS_PROMPT,
        question=_clean(question),
        reference=_clean(reference),
        answer=_clean(answer),
    )
    verdict, response = llm.complete_structured(
        [Message(role="user", content=prompt)], CorrectnessVerdict
    )
    return Judged(verdict.score, verdict.rationale, response.cost_usd)


Outcome = Literal["correct_answer", "correct_refusal", "wrong_refusal", "wrong_answer"]


def refusal_outcome(*, answerable: bool, refused: bool) -> Outcome:
    """What the system did compared with what it should have done."""
    if answerable:
        return "wrong_refusal" if refused else "correct_answer"
    return "correct_refusal" if refused else "wrong_answer"


def refusal_correct(*, answerable: bool, refused: bool) -> bool:
    return refusal_outcome(answerable=answerable, refused=refused) in (
        "correct_answer",
        "correct_refusal",
    )


def citation_validity(kept: int, dropped: int) -> float | None:
    """Share of the model's citations that passed the guard; None when it gave none."""
    total = kept + dropped
    return None if total == 0 else kept / total
