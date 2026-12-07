"""The stop condition of the agent (docs/01, section 7.2), decided by code and not by the model.

After every step (one `act -> tools -> reflect` cycle) the graph calls `decide`. The answer is
either `None` (go on) or the `StopReason`. Checked in this order:

    covered      every unit has at least `min_evidence` INDEPENDENT pieces of evidence
    timeout      the run lasts `timeout_s` seconds or more
    cost         the exploration budget is spent (`explore_share` of the cost cap; the rest is
                 kept for writing the answer)
    steps        `max_steps` steps are done
    no_progress  the last `no_progress_steps` steps added no new chunk_id
    model_done   the model said in `reflect` that it has enough

The model can only stop EARLIER (`model_done`); it can never extend a limit, because `decide` does
not ask it about anything but that last flag.

Units and independence
----------------------
A unit is what must be covered: `(area, company, fiscal_year)`. For a report there is one unit per
area and company; for a question the planner makes one area per sub-question, and for a
year-over-year question one unit per fiscal year, so one company's (or one year's) evidence cannot
cover the area of another.

Two chunks are independent when they cannot be the same statement: they come from different
documents, or from different sections, or lie at least `MIN_PARAGRAPH_GAP` paragraphs apart in the
same section (pages for a PDF). Two neighbouring paragraphs often continue one another, so they
count once.

Only evidence that was found by a call that served the unit's area, and whose best vector
cosine reached `min_relevance`, is in `area_evidence` at all (the `tools` node does that gating);
here we only count it.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from filinglens.core.schemas import Chunk

MIN_PARAGRAPH_GAP = 3


class StopReason(StrEnum):
    COVERED = "covered"
    TIMEOUT = "timeout"
    COST = "cost"
    STEPS = "steps"
    NO_PROGRESS = "no_progress"
    MODEL_DONE = "model_done"


@dataclass(frozen=True)
class Limits:
    max_steps: int = 12
    max_cost_usd: float = 0.20
    explore_share: float = 0.7  # of max_cost_usd; the rest pays for the answer
    min_evidence: int = 2
    timeout_s: float = 120.0
    no_progress_steps: int = 2
    min_relevance: float = 0.63


@dataclass(frozen=True, order=True)
class Unit:
    """One thing that must be covered with evidence."""

    area: str
    company: str
    fiscal_year: int | None = None  # None: any fiscal year of the company


def independent(a: Chunk, b: Chunk) -> bool:
    """True when `a` and `b` cannot be two sentences of the same passage."""
    if a.doc_id != b.doc_id or a.section != b.section:
        return True
    if a.paragraph is not None and b.paragraph is not None:
        return abs(a.paragraph - b.paragraph) >= MIN_PARAGRAPH_GAP
    if a.page is not None and b.page is not None:
        return a.page != b.page
    return a.chunk_id != b.chunk_id


def count_independent(chunks: Sequence[Chunk]) -> int:
    """The most chunks of `chunks` that are pairwise independent (greedy, in reading order, which
    is optimal because dependence is a distance on one line)."""
    ordered = sorted(chunks, key=lambda c: (c.doc_id, c.section or "", c.paragraph or c.page or 0))
    picked: list[Chunk] = []
    for chunk in ordered:
        if all(independent(chunk, other) for other in picked):
            picked.append(chunk)
    return len(picked)


def unit_evidence(
    unit: Unit, area_evidence: Mapping[str, Sequence[str]], evidence: Mapping[str, Chunk]
) -> list[Chunk]:
    """The chunks found for the unit's area that belong to its company (and fiscal year)."""
    chunks = (evidence[i] for i in dict.fromkeys(area_evidence.get(unit.area, ())) if i in evidence)
    return [
        c
        for c in chunks
        if c.company == unit.company and (unit.fiscal_year is None or c.year == unit.fiscal_year)
    ]


def coverage(
    units: Sequence[Unit], area_evidence: Mapping[str, Sequence[str]], evidence: Mapping[str, Chunk]
) -> dict[Unit, int]:
    """Independent evidence found so far, per unit."""
    return {u: count_independent(unit_evidence(u, area_evidence, evidence)) for u in units}


def decide(
    *,
    units: Sequence[Unit],
    area_evidence: Mapping[str, Sequence[str]],
    evidence: Mapping[str, Chunk],
    steps: int,
    cost_usd: float,
    elapsed_s: float,
    new_per_step: Sequence[int],
    model_done: bool,
    limits: Limits,
) -> StopReason | None:
    """Should the agent stop now? `None` means go on. See the module text for the order."""
    found = coverage(units, area_evidence, evidence)
    if units and all(n >= limits.min_evidence for n in found.values()):
        return StopReason.COVERED
    if elapsed_s >= limits.timeout_s:
        return StopReason.TIMEOUT
    if cost_usd >= limits.max_cost_usd * limits.explore_share:
        return StopReason.COST
    if steps >= limits.max_steps:
        return StopReason.STEPS
    recent = new_per_step[-limits.no_progress_steps :]
    if len(recent) == limits.no_progress_steps and not any(recent):
        return StopReason.NO_PROGRESS
    if model_done:
        return StopReason.MODEL_DONE
    return None
