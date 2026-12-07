"""The state of the agent graph (docs/01, section 7.2): everything a node reads and writes."""

from typing import Any, Literal, TypedDict

from pydantic import BaseModel, Field

from filinglens.agent.stop import Unit
from filinglens.core.schemas import Chunk


class PlanArea(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{1,40}$")
    title: str
    queries: list[str] = Field(min_length=1, max_length=3)
    companies: list[str] = Field(min_length=1)
    fiscal_years: list[int] = Field(default_factory=list)


class PlanOutput(BaseModel):
    areas: list[PlanArea] = Field(min_length=1, max_length=4)


class ToolCall(BaseModel):
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    area: str


class ActOutput(BaseModel):
    calls: list[ToolCall] = Field(default_factory=list, max_length=3)


class Gap(BaseModel):
    area: str
    company: str
    query: str


class ReflectOutput(BaseModel):
    done: bool = False
    gaps: list[Gap] = Field(default_factory=list, max_length=3)


class LogEntry(BaseModel):
    step: int
    tool: str
    area: str
    args: str
    ok: bool
    new_chunks: int
    best_score: float | None = None
    counted: bool = False  # the evidence passed the relevance gate and went to the area
    error: str | None = None
    note: str = ""


class AgentState(TypedDict, total=False):
    task: Literal["report", "question"]
    question: str
    companies: list[str]
    plan: list[PlanArea]
    units: list[Unit]
    gaps: list[Gap]  # the searches suggested for the next step
    pending_calls: list[ToolCall]
    evidence: dict[str, Chunk]  # chunk_id -> chunk, deduplicated
    area_evidence: dict[str, list[str]]  # area id -> chunk_ids that passed the relevance gate
    new_per_step: list[int]  # how many new chunk_ids each step added
    log: list[LogEntry]
    steps: int
    tokens_in: int
    tokens_out: int
    cost_usd: float
    model: str
    started_at: float
    model_done: bool
    stop_reason: str | None
    llm_failures: int
    result: Any  # Report or Answer, set by the guard node
    dropped: int  # findings (report) or citations (question) the guard removed
    guard_notes: list[str]  # why the guard dropped a finding or the answer was a refusal
