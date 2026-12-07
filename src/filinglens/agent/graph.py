"""The agent graph (docs/01, section 7.2; ADR 0001): plan -> act -> tools -> reflect -> synthesize
-> guard, with the stop condition checked in code after `reflect` (agent/stop.py).

    plan        reads the task and the indexed companies; writes `plan`, `units`, first `gaps`.
                A report starts from the eight fixed areas (no model call); a question is broken
                into 1-4 sub-questions (areas) by the model.
    act         reads coverage, `gaps` and the log; the model picks at most 3 tool calls and
                writes `pending_calls` (when the model fails, the suggested searches are used).
    tools       runs the calls, adds chunks to `evidence`, and puts them into `area_evidence` of
                the area the call served when the call's best vector cosine reaches the relevance
                threshold. Counts the step and the new chunk_ids.
    reflect     reads coverage; the model says `done` and suggests new `gaps`. Then the CODE runs
                `decide`; a stop reason sends the graph to `synthesize`, otherwise back to `act`.
    synthesize  reads only `evidence`/`area_evidence`: findings per area (report) or one answer
                (question), written by the model with citations.
    guard       citation guard over everything the model wrote; findings without a source drop.

Every model failure in `act` and `reflect` has a deterministic fallback, so a bad answer of the
model costs a step, not the run.
"""

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any, Literal

import structlog
from langgraph.graph import END, START, StateGraph

from filinglens.agent.state import (
    ActOutput,
    AgentState,
    Gap,
    LogEntry,
    PlanArea,
    PlanOutput,
    ReflectOutput,
    ToolCall,
)
from filinglens.agent.stop import (
    Limits,
    StopReason,
    Unit,
    Verdict,
    answered_units,
    coverage,
    decide,
    unit_evidence,
)
from filinglens.agent.tools import Tool, ToolResult, catalog
from filinglens.baseline.areas import AREAS, Area
from filinglens.baseline.report import (
    AreaOutput,
    _executive_summary,
    to_finding,
)
from filinglens.core.guards import GuardResult, guard_findings, verify_text
from filinglens.core.interfaces import LLMClient, LLMResponse, Message
from filinglens.core.llm import LLMInvalidOutputError, LLMUnavailableError
from filinglens.core.prompts import render_prompt
from filinglens.core.qa import (
    INSUFFICIENT,
    QAOutput,
    facts_source,
    format_documents,
    periods_of,
)
from filinglens.core.schemas import Answer, Chunk, Citation, Finding, Report, ScoredChunk
from filinglens.evals.evidence import evidence_rows

log = structlog.get_logger()

PLAN_PROMPT = "agent_plan_v1"
ACT_PROMPT = "agent_act_v1"
REFLECT_PROMPT = "agent_reflect_v2"
REPORT_PROMPT = "report_v2"
QA_PROMPT = "qa_v4"
NL = chr(10)
MAX_CALLS_PER_STEP = 3
PLAN_ATTEMPTS = 2
MAX_SYNTHESIS_CHUNKS = 10
MODEL_FAILURES = (LLMUnavailableError, LLMInvalidOutputError)


@dataclass
class AgentDeps:
    llm: LLMClient
    tools: Mapping[str, Tool]
    limits: Limits = field(default_factory=Limits)
    facts_of: Callable[[str], str] = lambda company: ""
    years_of: Callable[[str], Sequence[int]] = lambda company: ()
    clock: Callable[[], float] = time.monotonic


@dataclass
class AgentResult:
    task: str
    result: Report | Answer
    stop_reason: str
    steps: int
    cost_usd: float
    tokens_in: int
    tokens_out: int
    log: list[LogEntry]
    coverage: dict[str, int]  # "area/company/year" -> independent pieces of evidence
    best_scores: list[float]  # best vector cosine of every counted or rejected search
    dropped: int
    llm_failures: int
    guard_notes: list[str] = field(default_factory=list)
    verdict_notes: list[str] = field(default_factory=list)
    evidence: list[dict[str, Any]] = field(default_factory=list)  # what the judge reads
    facts: str = ""


def _spend(state: AgentState, response: LLMResponse) -> dict[str, Any]:
    return {
        "cost_usd": state.get("cost_usd", 0.0) + response.cost_usd,
        "tokens_in": state.get("tokens_in", 0) + response.prompt_tokens,
        "tokens_out": state.get("tokens_out", 0) + response.completion_tokens,
        "model": response.model,
    }


def _unit_name(unit: Unit) -> str:
    return f"{unit.area}/{unit.company}/{unit.fiscal_year or 'any'}"


def _task_limits(state: AgentState, limits: Limits) -> Limits:
    """The limits with the evidence a unit needs for this task (reports 2, questions 1)."""
    return replace(limits, min_evidence=limits.need(state["task"]))


def _coverage_text(state: AgentState, limits: Limits) -> str:
    need = limits.need(state["task"])
    answered = set(state.get("answered", []))
    found = coverage(state["units"], state.get("area_evidence", {}), state.get("evidence", {}))
    return NL.join(
        f"- area_id `{u.area}`, company {u.company}, fiscal year {u.fiscal_year or 'any'}: "
        f"{n} of {need} independent pieces; answered: {'yes' if u in answered else 'not yet'}"
        for u, n in sorted(found.items())
    )


def _verdict_note(state: AgentState, verdict: Verdict, accepted: set[Unit]) -> str:
    """One line for the record: what the model claimed and whether the code accepted it."""
    unit = Unit(verdict.area, verdict.company, verdict.fiscal_year)
    known = unit in set(state["units"])
    ok = unit in accepted
    return (
        f"step {state.get('steps', 0)} {_unit_name(unit)} answered={verdict.answered} "
        f"ids={list(verdict.chunk_ids)} -> {'accepted' if ok else 'rejected'}"
        + ("" if known else " (no such unit)")
    )


def _evidence_text(state: AgentState) -> str:
    """What the reflect step reads: per unit, the chunks that passed the relevance gate (id, source
    label and the start of the text), so the model can say which of them answer it."""
    evidence = state.get("evidence", {})
    titles = {a.id: a.title for a in state["plan"]}
    blocks: list[str] = []
    for unit in state["units"]:
        chunks = unit_evidence(unit, state.get("area_evidence", {}), evidence)
        head = (
            f"UNIT area_id `{unit.area}` ({titles.get(unit.area, '')}), company {unit.company}, "
            f"fiscal_year {unit.fiscal_year or 'null'}:"
        )
        rows = [f"  - chunk_id {c.chunk_id} [{c.source_label}]: {c.text[:260]}" for c in chunks[:5]]
        blocks.append(NL.join([head, *(rows or ["  (no relevant chunk yet)"])]))
    return NL.join(blocks)


def _outcome(entry: LogEntry) -> str:
    """What a call came to, in words the model can act on."""
    if not entry.ok:
        return f"FAILED: {entry.error}"
    text = f"{entry.new_chunks} new relevant chunks"
    if entry.best_score is not None and not entry.counted:
        text += f" (best similarity {entry.best_score:.2f}: not about the topic, or nothing found)"
    return f"{text}. {entry.note}".strip()


def _log_text(state: AgentState) -> str:
    rows = [
        f"step {e.step}: {e.tool}({e.args}) for {e.area}: {_outcome(e)}"
        for e in state.get("log", [])[-8:]
    ]
    return "\n".join(rows) or "(nothing yet)"


def _gaps_text(gaps: Sequence[Gap]) -> str:
    return "\n".join(f'- area {g.area}, company {g.company}: "{g.query}"' for g in gaps) or "(none)"


def _args_text(args: Mapping[str, Any]) -> str:
    return ", ".join(f"{k}={v!r}" for k, v in sorted(args.items()))


def _first_gaps(plan: Sequence[PlanArea]) -> list[Gap]:
    return [Gap(area=a.id, company=c, query=a.queries[0]) for a in plan for c in a.companies]


def _used_queries(state: AgentState) -> set[str]:
    return {e.args for e in state.get("log", [])}


def fallback_gaps(state: AgentState, limits: Limits) -> list[Gap]:
    """Without the model: for each unit that lacks evidence, the next query of its area that was
    not tried yet."""
    found = coverage(state["units"], state.get("area_evidence", {}), state.get("evidence", {}))
    used = _used_queries(state)
    plan = {a.id: a for a in state["plan"]}
    gaps: list[Gap] = []
    answered = set(state.get("answered", []))
    for unit, count in found.items():
        if count >= limits.need(state["task"]) and unit in answered:
            continue
        for query in plan[unit.area].queries:
            if not any(query in text for text in used):
                gaps.append(Gap(area=unit.area, company=unit.company, query=query))
                break
    return gaps[:MAX_CALLS_PER_STEP]


def _with(state: AgentState, updates: Mapping[str, Any]) -> AgentState:
    """The state with the cost counters a node has already spent in this call."""
    merged: AgentState = {**state, **updates}  # type: ignore[typeddict-item]
    return merged


def build_graph(deps: AgentDeps) -> Any:
    limits = deps.limits

    def call_llm(state: AgentState, prompt: str, schema: type[Any]) -> tuple[Any, dict[str, Any]]:
        output, response = deps.llm.complete_structured(
            [Message(role="user", content=prompt)], schema
        )
        return output, _spend(state, response)

    # --- plan ------------------------------------------------------------------------------

    def plan(state: AgentState) -> dict[str, Any]:
        companies = state["companies"]
        updates: dict[str, Any] = {}
        if state["task"] == "report":
            areas = [
                PlanArea(
                    id=a.id,
                    title=a.title,
                    queries=list(a.queries[:2]),
                    companies=list(companies),
                )
                for a in AREAS
            ]
        else:
            years = {c: sorted(deps.years_of(c)) for c in companies}
            prompt = render_prompt(
                PLAN_PROMPT,
                companies=", ".join(companies),
                years="; ".join(f"{c}: {y}" for c, y in years.items()),
                question=state["question"].replace("</question", "&lt;/question"),
            )
            planned: list[PlanArea] | None = None
            for attempt in range(PLAN_ATTEMPTS):  # one retry: a bad plan costs the whole run
                try:
                    output, spent = call_llm(_with(state, updates), prompt, PlanOutput)
                    updates.update(spent)
                    planned = _clean_plan(output.areas, companies) or None
                except MODEL_FAILURES as error:
                    log.warning("agent_plan_failed", attempt=attempt, error=str(error))
                    updates["llm_failures"] = (
                        updates.get("llm_failures", state.get("llm_failures", 0)) + 1
                    )
                if planned:
                    break
            if planned:
                areas = planned
            else:
                areas = [
                    PlanArea(
                        id="question",
                        title="The question",
                        queries=[state["question"][:300]],
                        companies=list(companies),
                    )
                ]
        units: list[Unit] = []
        for a in areas:
            wanted: Sequence[int | None] = a.fiscal_years or [None]
            units += [Unit(a.id, c, y) for c in a.companies for y in wanted]
        return {**updates, "plan": areas, "units": units, "gaps": _first_gaps(areas)}

    def _clean_plan(areas: Sequence[PlanArea], companies: Sequence[str]) -> list[PlanArea]:
        """The model may only name companies that were asked for, and area ids are unique."""
        seen: set[str] = set()
        cleaned: list[PlanArea] = []
        for area in areas:
            wanted = [c for c in area.companies if c in companies] or list(companies)
            ident = area.id if area.id not in seen else f"{area.id}_{len(seen)}"
            seen.add(ident)
            cleaned.append(area.model_copy(update={"id": ident, "companies": wanted}))
        return cleaned

    # --- act -------------------------------------------------------------------------------

    def act(state: AgentState) -> dict[str, Any]:
        gaps = state.get("gaps", [])
        fallback = [
            ToolCall(
                tool="search_filings",
                args={"company": g.company, "query": g.query},
                area=g.area,
            )
            for g in gaps[:MAX_CALLS_PER_STEP]
        ]
        if not gaps:
            return {"pending_calls": []}
        prompt = render_prompt(
            ACT_PROMPT,
            tools=catalog(deps.tools),
            step=str(state.get("steps", 0) + 1),
            max_steps=str(limits.max_steps),
            need=str(limits.need(state["task"])),
            coverage=_coverage_text(state, limits),
            gaps=_gaps_text(gaps),
            log=_log_text(state),
        )
        try:
            output, spent = call_llm(state, prompt, ActOutput)
        except MODEL_FAILURES as error:
            log.warning("agent_act_failed", error=str(error))
            return {
                "pending_calls": fallback,
                "llm_failures": state.get("llm_failures", 0) + 1,
            }
        # the last step found nothing: the model's calls did not work, so the code's own
        # searches (untried queries of the plan) go first
        stuck = bool(state.get("new_per_step")) and state["new_per_step"][-1] == 0
        calls = fallback if stuck and fallback else output.calls or fallback
        return {**spent, "pending_calls": calls}

    # --- tools -----------------------------------------------------------------------------

    def tools(state: AgentState) -> dict[str, Any]:
        evidence = dict(state.get("evidence", {}))
        area_evidence = {k: list(v) for k, v in state.get("area_evidence", {}).items()}
        entries = list(state.get("log", []))
        step = state.get("steps", 0) + 1
        known_areas = {a.id for a in state["plan"]}
        seen = {(e.tool, e.args) for e in entries}
        new_total = 0
        for call in state.get("pending_calls", [])[:MAX_CALLS_PER_STEP]:
            args_text = _args_text(call.args)
            entry = LogEntry(
                step=step, tool=call.tool, area=call.area, args=args_text, ok=False, new_chunks=0
            )
            call = call.model_copy(update={"area": call.area.split("/")[0].strip()})
            entry.area = call.area
            tool = deps.tools.get(call.tool)
            if tool is None:
                entry.error = f"unknown tool '{call.tool}'; use one of {sorted(deps.tools)}"
            elif call.area not in known_areas:
                entry.error = f"unknown area '{call.area}'; use one of {sorted(known_areas)}"
            elif (call.tool, args_text) in seen:
                entry.error = "duplicate call: it was already made"
            else:
                seen.add((call.tool, args_text))
                result = tool(call.args)
                entry.ok, entry.error, entry.note = result.ok, result.error, result.note
                entry.best_score = result.best_vector_score
                counted = _passes_gate(result, limits)
                entry.counted = counted
                fresh = [c for c in result.chunks if c.chunk_id not in evidence]
                entry.new_chunks = len(fresh) if counted else 0
                new_total += entry.new_chunks
                _store(result, evidence, area_evidence, call.area, counted, deps)
            entries.append(entry)
        return {
            "evidence": evidence,
            "area_evidence": area_evidence,
            "log": entries,
            "steps": step,
            "new_per_step": [*state.get("new_per_step", []), new_total],
            "pending_calls": [],
        }

    # --- reflect (+ the stop check in code) --------------------------------------------------

    def reflect(state: AgentState) -> dict[str, Any]:
        updates: dict[str, Any] = {}
        elapsed = deps.clock() - state["started_at"]
        # a limit that is already hit ends the run without asking the model; "covered" cannot
        # be reached before the first reflect, so this check is about limits only
        pre = _decide(state, elapsed, reflected=False)
        if pre is None:
            prompt = render_prompt(
                REFLECT_PROMPT,
                need=str(limits.need(state["task"])),
                coverage=_coverage_text(state, limits),
                evidence=_evidence_text(state),
                facts=_facts_block(state["companies"], deps) or "(none)",
                log=_log_text(state),
            )
            try:
                output, spent = call_llm(state, prompt, ReflectOutput)
                updates.update(spent)
                verdicts = [
                    Verdict(v.area, v.company, v.fiscal_year, v.answered, tuple(v.chunk_ids))
                    for v in output.verdicts
                ]
                facts = {c: deps.facts_of(c) for c in state["companies"]}
                accepted = answered_units(
                    state["units"],
                    verdicts,
                    state.get("area_evidence", {}),
                    state.get("evidence", {}),
                    facts,
                )
                text_only = answered_units(
                    state["units"],
                    verdicts,
                    state.get("area_evidence", {}),
                    state.get("evidence", {}),
                )
                updates["by_facts"] = sorted({*state.get("by_facts", []), *accepted - text_only})
                updates["answered"] = sorted({*state.get("answered", []), *accepted})
                updates["verdict_notes"] = [
                    *state.get("verdict_notes", []),
                    *(_verdict_note(state, v, accepted) for v in verdicts),
                ]
                updates["reflections"] = state.get("reflections", 0) + 1
                updates["gaps"] = [
                    g for g in output.gaps if g.area in {a.id for a in state["plan"]}
                ]
            except MODEL_FAILURES as error:
                log.warning("agent_reflect_failed", error=str(error))
                updates["llm_failures"] = state.get("llm_failures", 0) + 1
        merged = _with(state, updates)
        gaps = updates.get("gaps") or fallback_gaps(merged, _task_limits(state, limits))
        reason = _decide(
            merged,
            deps.clock() - state["started_at"],
            reflected=merged.get("reflections", 0) > 0,
        )
        return {**updates, "gaps": gaps, "stop_reason": reason.value if reason else None}

    def _decide(state: AgentState, elapsed: float, *, reflected: bool) -> StopReason | None:
        return decide(
            units=state["units"],
            area_evidence=state.get("area_evidence", {}),
            evidence=state.get("evidence", {}),
            steps=state.get("steps", 0),
            cost_usd=state.get("cost_usd", 0.0),
            elapsed_s=elapsed,
            new_per_step=state.get("new_per_step", []),
            answered=state.get("answered", []),
            by_facts=state.get("by_facts", []),
            reflected=reflected,
            limits=_task_limits(state, limits),
        )

    def route(state: AgentState) -> Literal["act", "synthesize"]:
        return "synthesize" if state.get("stop_reason") else "act"

    # --- synthesize ------------------------------------------------------------------------

    def synthesize(state: AgentState) -> dict[str, Any]:
        updates: dict[str, Any] = {}
        evidence = state.get("evidence", {})
        companies = state["companies"]
        facts = _facts_block(companies, deps)
        if state["task"] == "report":
            drafts: list[tuple[Area, AreaOutput]] = []
            for area in AREAS:
                chunks = _area_chunks(state, area.id)
                if not chunks:
                    continue
                prompt = render_prompt(
                    REPORT_PROMPT,
                    company=", ".join(companies),
                    risk_areas=f"{area.id} ({area.title})" if area.risk else "(none)",
                    growth_areas=f"{area.id} ({area.title})" if area.growth else "(none)",
                    facts=facts or "(none)",
                    documents=format_documents(chunks),
                )
                try:
                    output, spent = call_llm(_with(state, updates), prompt, AreaOutput)
                except MODEL_FAILURES as error:
                    log.warning("agent_synthesis_failed", area=area.id, error=str(error))
                    updates["llm_failures"] = state.get("llm_failures", 0) + 1
                    continue
                updates.update(spent)
                drafts.append((area, output))
            return {**updates, "result": drafts}
        chunks = _area_chunks(state, None)
        qa: QAOutput | None = None
        if chunks:
            prompt = render_prompt(
                QA_PROMPT,
                question=state["question"],
                company=", ".join(companies),
                facts=facts or "(none)",
                documents=format_documents(chunks),
            )
            try:
                qa, spent = call_llm(state, prompt, QAOutput)
                updates.update(spent)
            except MODEL_FAILURES as error:
                log.warning("agent_synthesis_failed", error=str(error))
                updates["llm_failures"] = state.get("llm_failures", 0) + 1
        return {**updates, "result": qa, "evidence": evidence}

    # --- guard -----------------------------------------------------------------------------

    def guard(state: AgentState) -> dict[str, Any]:
        companies = state["companies"]
        facts = _facts_block(companies, deps)
        year = max((c.year for c in state.get("evidence", {}).values()), default=0)
        extra = [src] if (src := facts_source(", ".join(companies), facts, year)) else []
        # the facts block can be cited (ADR 0007), so it is a source like any chunk
        evidence = {**state.get("evidence", {}), **{c.chunk_id: c for c in extra}}
        if state["task"] == "report":
            risks: list[Finding] = []
            growth: list[Finding] = []
            dropped = 0
            notes: list[str] = []

            def note_drop(finding: Finding, result: GuardResult[Citation]) -> None:
                notes.append(_drop_note(finding.title, result))

            for _area, output in state.get("result") or []:
                kept_r, lost_r = guard_findings(
                    [to_finding(f, evidence) for f in output.risks],
                    evidence,
                    note_drop,
                    extra,
                )
                kept_g, lost_g = guard_findings(
                    [to_finding(f, evidence) for f in output.growth_opportunities],
                    evidence,
                    note_drop,
                    extra,
                )
                risks += kept_r
                growth += kept_g
                dropped += lost_r + lost_g
            summary, summary_cost = _executive_summary(
                ", ".join(companies), risks, growth, evidence, deps.llm
            )
            cited = [evidence[c.chunk_id] for f in [*risks, *growth] for c in f.citations]
            if not risks and not growth:
                summary = _empty_report_text(state, dropped)
            report = Report(
                company=", ".join(companies),
                executive_summary=summary,
                risks=risks,
                growth_opportunities=growth,
                dropped_findings=dropped,
                periods=periods_of(cited),
                model=state.get("model", ""),
                prompt_version=f"agent:{REPORT_PROMPT}",
            )
            return {
                "result": report,
                "dropped": dropped,
                "guard_notes": notes,
                "cost_usd": state.get("cost_usd", 0.0) + summary_cost,
            }
        output = state.get("result")
        answer = Answer(answer=INSUFFICIENT, citations=[], insufficient_evidence=True)
        dropped = 0
        qa_notes: list[str] = []
        if not state.get("evidence"):
            qa_notes.append("refusal: no evidence passed the relevance gate")
        elif not isinstance(output, QAOutput):
            qa_notes.append("refusal: the model gave no usable answer")
        if isinstance(output, QAOutput):
            checked = verify_text(
                output.answer, output.citations, evidence, extra, state["question"]
            )
            dropped = len(checked.dropped)
            if checked.ok:
                # a refusal in the model's own words passes the same guard (ADR 0007)
                if output.insufficient_evidence:
                    qa_notes.append("the model said the evidence is insufficient, with citations")
                answer = Answer(
                    answer=output.answer,
                    citations=[
                        Citation(
                            chunk_id=c.chunk_id,
                            source_label=evidence[c.chunk_id].source_label,
                            quote=c.quote,
                        )
                        for c in checked.kept
                    ],
                    insufficient_evidence=output.insufficient_evidence,
                    periods=periods_of([evidence[c.chunk_id] for c in checked.kept]),
                )
            elif output.insufficient_evidence:
                qa_notes.append(
                    "refusal: the model said the evidence is insufficient (standard text shown): "
                    + _drop_note("refusal", checked)
                )
            else:
                qa_notes.append("refusal by the guard: " + _drop_note("answer", checked))
        return {"result": answer, "dropped": dropped, "guard_notes": qa_notes}

    # --- the graph -------------------------------------------------------------------------

    graph = StateGraph(AgentState)
    graph.add_node("plan", plan)
    graph.add_node("act", act)
    graph.add_node("tools", tools)
    graph.add_node("reflect", reflect)
    graph.add_node("synthesize", synthesize)
    graph.add_node("guard", guard)
    graph.add_edge(START, "plan")
    graph.add_edge("plan", "act")
    graph.add_edge("act", "tools")
    graph.add_edge("tools", "reflect")
    graph.add_conditional_edges("reflect", route, {"act": "act", "synthesize": "synthesize"})
    graph.add_edge("synthesize", "guard")
    graph.add_edge("guard", END)
    return graph.compile()


# --- helpers used by the nodes -------------------------------------------------------------------


def _drop_note(title: str, result: GuardResult[Any]) -> str:
    """One line for the log: which citation checks and numbers made the guard drop `title`."""
    reasons = [f"{d.reason.value} [{d.chunk_id}]" for d in result.dropped]
    if not result.kept and not result.dropped:
        reasons.append("no citation given")
    if result.unsupported_numbers:
        reasons.append(f"unsupported numbers {result.unsupported_numbers}")
    return f"{title[:70]}: " + "; ".join(reasons or ["no valid citation"])


def _empty_report_text(state: AgentState, dropped: int) -> str:
    """Say plainly why a report has no findings instead of a bland sentence."""
    company = ", ".join(state["companies"])
    if not state.get("evidence"):
        why = "no relevant evidence was found in the indexed filings"
    elif dropped:
        why = f"{dropped} drafted findings were removed because their citations did not verify"
    else:
        why = "the evidence that was found produced no finding"
    failures = state.get("llm_failures", 0)
    extra = f" The model failed {failures} time(s) during the run." if failures else ""
    reason = state.get("stop_reason") or "unknown"
    return f"No report for {company}: {why}. The run stopped with '{reason}'.{extra}"


def _passes_gate(result: ToolResult, limits: Limits) -> bool:
    """Evidence counts for an area only when the call found something that is about the topic: the
    best vector cosine reached the threshold (tools that report no score count as passing)."""
    if not result.ok or not result.chunks:
        return False
    return result.best_vector_score is None or result.best_vector_score >= limits.min_relevance


def _store(
    result: ToolResult,
    evidence: dict[str, Chunk],
    area_evidence: dict[str, list[str]],
    area: str,
    counted: bool,
    deps: AgentDeps,
) -> None:
    """Chunks go to `evidence` (so the guard knows them) and, when counted, to the area."""
    for tool_chunk in result.chunks:
        if tool_chunk.chunk_id not in evidence:
            full = _full_chunk(tool_chunk.chunk_id, tool_chunk, deps)
            evidence[tool_chunk.chunk_id] = full
        if counted:
            area_evidence.setdefault(area, []).append(tool_chunk.chunk_id)


def _full_chunk(chunk_id: str, tool_chunk: Any, deps: AgentDeps) -> Chunk:
    """The chunk as the tool returned it. The text is trimmed to 900 characters by the tool; the
    guard checks quotes against what the model saw, which is exactly this text."""
    return Chunk(
        chunk_id=chunk_id,
        text=tool_chunk.text,
        company=tool_chunk.company,
        doc_id=tool_chunk.doc_id,
        doc_type="10-K",
        year=tool_chunk.fiscal_year,
        period_end=date.fromisoformat(tool_chunk.period_end) if tool_chunk.period_end else None,
        location=tool_chunk.source_label,
        section=tool_chunk.section,
        paragraph=tool_chunk.paragraph,
        page=tool_chunk.page,
        source_label=tool_chunk.source_label,
    )


def _facts_block(companies: Sequence[str], deps: AgentDeps) -> str:
    blocks = [(c, deps.facts_of(c)) for c in companies]
    return "\n".join(f"Company: {c}\n{text}" for c, text in blocks if text)


def _area_chunks(state: AgentState, area: str | None) -> list[ScoredChunk]:
    """The chunks of one area (or of all areas) in the order they were found, at most
    MAX_SYNTHESIS_CHUNKS, as scored chunks for the prompt formatter."""
    evidence = state.get("evidence", {})
    area_evidence = state.get("area_evidence", {})
    ids = (
        area_evidence.get(area, [])
        if area is not None
        else [i for ids in area_evidence.values() for i in ids]
    )
    unique = [i for i in dict.fromkeys(ids) if i in evidence][:MAX_SYNTHESIS_CHUNKS]
    return [ScoredChunk(chunk=evidence[i], score=1.0) for i in unique]


def initial_state(
    task: Literal["report", "question"],
    question: str,
    companies: Sequence[str],
    now: float,
) -> AgentState:
    return {
        "task": task,
        "question": question,
        "companies": list(companies),
        "evidence": {},
        "area_evidence": {},
        "new_per_step": [],
        "log": [],
        "steps": 0,
        "tokens_in": 0,
        "tokens_out": 0,
        "cost_usd": 0.0,
        "started_at": now,
        "llm_failures": 0,
        "answered": [],
        "by_facts": [],
        "reflections": 0,
    }


def run_agent(
    deps: AgentDeps,
    task: Literal["report", "question"],
    companies: Sequence[str],
    question: str = "",
) -> AgentResult:
    """Run the graph to the end and return the result with how it stopped."""
    graph = build_graph(deps)
    final: AgentState = graph.invoke(initial_state(task, question, companies, deps.clock()))
    found = coverage(final["units"], final.get("area_evidence", {}), final.get("evidence", {}))
    return AgentResult(
        task=task,
        result=final["result"],
        stop_reason=final.get("stop_reason") or StopReason.STEPS.value,
        steps=final.get("steps", 0),
        cost_usd=final.get("cost_usd", 0.0),
        tokens_in=final.get("tokens_in", 0),
        tokens_out=final.get("tokens_out", 0),
        log=final.get("log", []),
        coverage={_unit_name(u): n for u, n in found.items()},
        best_scores=[e.best_score for e in final.get("log", []) if e.best_score is not None],
        dropped=final.get("dropped", 0),
        llm_failures=final.get("llm_failures", 0),
        guard_notes=final.get("guard_notes", []),
        verdict_notes=final.get("verdict_notes", []),
        evidence=evidence_rows(
            [ScoredChunk(chunk=c, score=1.0) for c in final.get("evidence", {}).values()],
            {c.chunk_id for c in getattr(final["result"], "citations", [])},
        ),
        facts=_facts_block(companies, deps),
    )


__all__ = ["AgentDeps", "AgentResult", "build_graph", "run_agent"]
