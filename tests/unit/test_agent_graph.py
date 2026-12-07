import json
from datetime import date
from types import SimpleNamespace
from typing import Any

from filinglens.agent.graph import AgentDeps, run_agent
from filinglens.agent.stop import Limits
from filinglens.agent.tools import ToolBox, build_tools
from filinglens.core.interfaces import Retrieval
from filinglens.core.qa import INSUFFICIENT
from filinglens.core.schemas import Answer, Chunk, Report, ScoredChunk
from tests.fakes import FakeLLM

QUOTE = "single source suppliers located in Asia"


def chunk(i: int, section: str = "Item 1A", company: str = "apple") -> Chunk:
    return Chunk(
        chunk_id=f"{company}-{section[-2:]}-{i}",
        text=f"Para {i}: the company relies on {QUOTE} and tariffs matter.",
        company=company,
        doc_id=f"{company}_10-K_2026",
        doc_type="10-K",
        year=2026,
        period_end=date(2026, 9, 26),
        location=f"{section}:{i}",
        section=section,
        paragraph=i,
        source_label=f"{company}_10-K_2026, {section}, para {i}",
    )


class ScriptRetriever:
    """Returns the next list of chunks of the script for each search (the last one repeats)."""

    def __init__(self, script: list[list[Chunk]], best: float = 0.8) -> None:
        self.script = script
        self.best = best
        self.calls: list[dict[str, Any]] = []

    def retrieve(self, query: str, **kw: Any) -> Retrieval:
        self.calls.append({"query": query, **kw})
        hits = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        return Retrieval([ScoredChunk(chunk=c, score=0.9) for c in hits], self.best)


def deps(
    retriever: ScriptRetriever, llm: FakeLLM, limits: Limits | None = None, clock: Any = None
) -> AgentDeps:
    box = ToolBox(
        retriever=retriever,
        companies=lambda: ["apple", "walmart"],
        tickers={"apple": "AAPL", "walmart": "WMT"},
        periods_of=lambda company: [(2026, date(2026, 9, 26))],
    )
    extra: dict[str, Any] = {"clock": clock} if clock else {}
    return AgentDeps(llm, build_tools(box), limits or Limits(), **extra)


# --- scripted answers of the model ---------------------------------------------------------------


def plan(*queries: str) -> str:
    return json.dumps(
        {
            "areas": [
                {
                    "id": "supply",
                    "title": "Supply",
                    "queries": list(queries),
                    "companies": ["apple"],
                }
            ]
        }
    )


def act(query: str, area: str = "supply", tool: str = "search_filings") -> str:
    args = {"company": "apple", "query": query}
    return json.dumps({"calls": [{"tool": tool, "args": args, "area": area}]})


def reflect(*ids: str, area: str = "supply") -> str:
    """The model's verdict for the unit (area, apple): yes with the given chunk ids, or no."""
    verdict = {
        "area": area,
        "company": "apple",
        "fiscal_year": None,
        "answered": bool(ids),
        "chunk_ids": list(ids),
    }
    return json.dumps({"verdicts": [verdict], "gaps": []})


def yes() -> str:
    return reflect("apple-1A-1")


def qa(
    answer: str = "Apple depends on single source suppliers.", insufficient: bool = False
) -> str:
    return json.dumps(
        {
            "answer": answer,
            "citations": [{"chunk_id": "apple-1A-1", "quote": QUOTE}],
            "insufficient_evidence": insufficient,
        }
    )


APART = [chunk(1), chunk(9)]  # independent: 8 paragraphs apart
NEIGHBOURS = [chunk(1), chunk(2)]


def ask(retriever: ScriptRetriever, script: list[str], **kw: Any) -> Any:
    llm = FakeLLM(script)
    return run_agent(deps(retriever, llm, **kw), "question", ["apple"], "Who supplies Apple?"), llm


# --- the order of the nodes and the stop reasons ----------------------------------------------


def test_the_graph_runs_plan_act_tools_reflect_synthesize_guard_and_stops_covered() -> None:
    result, llm = ask(ScriptRetriever([APART]), [plan("q1"), act("single source"), yes(), qa()])
    assert result.stop_reason == "covered" and result.steps == 1
    assert [e.tool for e in result.log] == ["search_filings"] and result.log[0].counted
    assert isinstance(result.result, Answer) and not result.result.insufficient_evidence
    assert result.result.citations[0].chunk_id == "apple-1A-1"
    assert len(llm.calls) == 4  # plan, act, reflect, synthesize
    assert result.coverage == {"supply/apple/any": 2}


def test_the_agent_stops_at_the_step_limit_even_when_it_wants_to_go_on() -> None:
    script = [plan("q1"), act("a one"), reflect(), act("a two"), reflect(), qa()]
    limits = Limits(max_steps=2, no_progress_steps=5)
    twins = [
        chunk(1).model_copy(update={"chunk_id": "twin-1"}),
        chunk(2).model_copy(update={"chunk_id": "twin-2"}),
    ]
    result, _ = ask(ScriptRetriever([NEIGHBOURS, twins]), script, limits=limits)  # dependent chunks
    assert result.stop_reason == "steps" and result.steps == 2


def test_two_steps_without_a_new_chunk_stop_the_agent() -> None:
    script = [
        plan("q1"),
        act("one"),
        reflect(),
        act("two"),
        reflect(),
        act("three"),
        reflect(),
        qa(),
    ]
    result, _ = ask(ScriptRetriever([NEIGHBOURS]), script)  # the same two neighbours every time
    assert result.stop_reason == "no_progress" and result.steps == 3


def test_the_exploration_budget_stops_the_agent_before_the_cost_cap() -> None:
    llm = FakeLLM([plan("q1"), act("one"), reflect(), qa()])
    llm.fake.cost = 0.001  # three calls = 0.003 >= 70% of 0.004
    limits = Limits(max_cost_usd=0.004)
    result = run_agent(
        deps(ScriptRetriever([NEIGHBOURS]), llm, limits), "question", ["apple"], "Q?"
    )
    assert result.stop_reason == "cost" and result.cost_usd >= 0.004


def test_the_timeout_stops_the_agent() -> None:
    ticks = iter([0.0, 500.0, 500.0, 500.0, 500.0])
    result, _ = ask(
        ScriptRetriever([NEIGHBOURS]),
        [plan("q1"), act("one"), reflect(), qa()],
        clock=lambda: next(ticks),
    )
    assert result.stop_reason == "timeout"


def test_the_model_cannot_end_the_run_by_claiming_an_answer_it_cannot_point_to() -> None:
    made_up = reflect("not-a-chunk")  # "answered", but the id is not in the evidence
    script = [plan("q1"), act("one"), made_up, act("two"), made_up, qa()]
    limits = Limits(max_steps=2, no_progress_steps=5)
    result, _ = ask(ScriptRetriever([APART, [chunk(20), chunk(30)]]), script, limits=limits)
    assert result.stop_reason == "steps" and result.steps == 2  # covered never happened


def test_enough_independent_evidence_does_not_stop_the_run_without_an_answered_verdict() -> None:
    script = [plan("q1"), act("one"), reflect(), act("two"), yes(), qa()]
    result, _ = ask(ScriptRetriever([APART, [chunk(20), chunk(30)]]), script)
    assert result.stop_reason == "covered" and result.steps == 2  # step 1 covered by count only


def test_the_stop_waits_for_the_first_reflect_even_when_a_limit_is_not_near() -> None:
    result, llm = ask(ScriptRetriever([APART]), [plan("q1"), act("one"), yes(), qa()])
    assert result.stop_reason == "covered"
    assert len(llm.calls) == 4  # the reflect call happened before the stop


# --- evidence handling ---------------------------------------------------------------------------


def test_a_search_that_is_not_about_the_topic_adds_no_evidence_to_the_area() -> None:
    result, _ = ask(
        ScriptRetriever([APART], best=0.4),
        [plan("q1"), act("one"), reflect(), act("two"), reflect(), qa()],
    )
    assert result.coverage == {"supply/apple/any": 0}
    assert not result.log[0].counted and result.best_scores[0] == 0.4
    assert result.stop_reason == "no_progress"
    assert isinstance(result.result, Answer) and result.result.insufficient_evidence
    assert result.result.answer == INSUFFICIENT  # nothing counted: the model was never asked


def test_a_made_up_tool_or_area_is_logged_as_an_error_and_the_run_goes_on() -> None:
    bad = json.dumps(
        {
            "calls": [
                {"tool": "browse_web", "args": {}, "area": "supply"},
                {
                    "tool": "search_filings",
                    "args": {"company": "apple", "query": "x y z"},
                    "area": "nope",
                },
            ]
        }
    )
    result, _ = ask(
        ScriptRetriever([APART]),
        [plan("plan query"), bad, reflect(), act("single source"), yes(), qa()],
    )
    assert [e.ok for e in result.log[:2]] == [False, False]
    assert "unknown tool" in str(result.log[0].error) and "unknown area" in str(result.log[1].error)
    assert result.stop_reason == "covered"


def test_the_same_call_twice_is_not_run_twice() -> None:
    script = [
        plan("plan query"),
        act("same"),
        reflect(),
        act("same"),
        reflect(),
        act("other"),
        reflect(),
        qa(),
    ]
    retriever = ScriptRetriever([NEIGHBOURS, [chunk(5), chunk(6)], [chunk(7), chunk(8)]])
    result, _ = ask(retriever, script, limits=Limits(max_steps=3, no_progress_steps=9))
    assert len(retriever.calls) == 2  # the duplicate in step 2 never reached the retriever
    assert "duplicate" in str(result.log[1].error)


# --- the model fails: the run does not --------------------------------------------------------


def test_when_act_fails_the_suggested_search_is_used_instead() -> None:
    script = [plan("first query"), "not json", "still not json", yes(), qa()]
    retriever = ScriptRetriever([APART])
    result, _ = ask(retriever, script)
    assert retriever.calls[0]["query"] == "first query"
    assert result.llm_failures == 1 and result.stop_reason == "covered"


def test_when_reflect_fails_the_run_goes_on_with_the_deterministic_gaps() -> None:
    script = [
        plan("first query", "second query"),
        act("one more"),
        "bad",
        "bad",
        act("second query"),
        yes(),
        qa(),
    ]  # step 2: covered
    result, _ = ask(ScriptRetriever([NEIGHBOURS, [chunk(6), chunk(9)]]), script)
    assert result.llm_failures == 1 and result.steps == 2


def test_when_the_plan_fails_one_area_with_the_question_is_used() -> None:
    script = [
        "bad",
        "bad",
        "bad",
        "bad",
        act("one", area="question"),
        reflect("apple-1A-1", area="question"),
        qa(),
    ]
    result, _ = ask(ScriptRetriever([APART]), script)  # both plan attempts fail
    assert result.llm_failures == 2 and list(result.coverage) == ["question/apple/any"]


def test_a_failed_plan_is_asked_for_once_more() -> None:
    script = ["bad", "bad", plan("q1"), act("one"), yes(), qa()]
    result, _ = ask(ScriptRetriever([APART]), script)
    assert result.llm_failures == 1 and list(result.coverage) == ["supply/apple/any"]


def test_after_a_step_that_found_nothing_the_plans_own_search_goes_first() -> None:
    script = [plan("first", "second"), act("model one"), reflect(), act("model two"), yes(), qa()]
    retriever = ScriptRetriever([[], APART])
    result, _ = ask(retriever, script)
    assert retriever.calls[0]["query"] == "model one"
    assert retriever.calls[1]["query"] == "first"  # not the model's "model two"
    assert result.stop_reason == "covered"


# --- the guard -----------------------------------------------------------------------------------


def test_an_answer_without_a_findable_quote_becomes_insufficient_evidence() -> None:
    wrong = json.dumps(
        {
            "answer": "Apple is fine.",
            "citations": [{"chunk_id": "apple-1A-1", "quote": "a sentence that is nowhere at all"}],
            "insufficient_evidence": False,
        }
    )
    result, _ = ask(ScriptRetriever([APART]), [plan("q1"), act("one"), yes(), wrong])
    assert isinstance(result.result, Answer) and result.result.insufficient_evidence
    assert result.dropped == 1


# --- a report ------------------------------------------------------------------------------------


def test_a_report_starts_from_the_fixed_areas_without_asking_the_model_to_plan() -> None:
    call = json.dumps(
        {
            "calls": [
                {
                    "tool": "search_filings",
                    "args": {"company": "apple", "query": "principal products"},
                    "area": "business_model",
                }
            ]
        }
    )
    area_output = json.dumps(
        {
            "executive_summary": "",
            "risks": [],
            "growth_opportunities": [
                {
                    "title": "Supplier strategy",
                    "severity": "Low",
                    "explanation": "Apple relies on suppliers.",
                    "citations": [{"chunk_id": "apple-1A-1", "quote": QUOTE}],
                }
            ],
        }
    )
    summary = json.dumps({"executive_summary": "Apple relies on suppliers."})
    llm = FakeLLM([call, area_output, summary])  # the limit is hit: reflect is not asked
    agent = deps(ScriptRetriever([APART]), llm, Limits(max_steps=1))
    result = run_agent(agent, "report", ["apple"])
    assert result.stop_reason == "steps" and isinstance(result.result, Report)
    assert len(result.coverage) == 8  # one unit per fixed area
    assert result.result.growth_opportunities[0].title == "Supplier strategy"
    assert result.dropped == 0


def test_a_report_without_evidence_says_so_instead_of_being_empty() -> None:
    call = json.dumps(
        {
            "calls": [
                {
                    "tool": "search_filings",
                    "args": {"company": "apple", "query": "principal products"},
                    "area": "business_model",
                }
            ]
        }
    )
    llm = FakeLLM([call])
    agent = deps(ScriptRetriever([[]], best=0.1), llm, Limits(max_steps=1))
    result = run_agent(agent, "report", ["apple"])
    assert isinstance(result.result, Report) and not result.result.risks
    assert result.result.executive_summary.startswith("No report for apple: no relevant evidence")
    assert "'steps'" in result.result.executive_summary


def test_the_reason_the_guard_drops_a_finding_is_recorded() -> None:
    call = json.dumps(
        {
            "calls": [
                {
                    "tool": "search_filings",
                    "args": {"company": "apple", "query": "principal products"},
                    "area": "business_model",
                }
            ]
        }
    )
    area_output = json.dumps(
        {
            "executive_summary": "",
            "risks": [
                {
                    "title": "Invented risk",
                    "severity": "High",
                    "explanation": "Apple is doomed.",
                    "citations": [{"chunk_id": "apple-1A-1", "quote": "text that is nowhere"}],
                }
            ],
            "growth_opportunities": [],
        }
    )
    llm = FakeLLM([call, area_output])
    agent = deps(ScriptRetriever([APART]), llm, Limits(max_steps=1))
    result = run_agent(agent, "report", ["apple"])
    assert result.dropped == 1 and len(result.guard_notes) == 1
    assert result.guard_notes[0].startswith("Invented risk:")
    assert "apple-1A-1" in result.guard_notes[0]
    assert result.result.executive_summary.startswith("No report for apple")  # type: ignore[union-attr]
    assert "1 drafted findings were removed" in result.result.executive_summary  # type: ignore[union-attr]


# --- the runner helpers --------------------------------------------------------------------------


def test_the_subset_is_stratified_with_comparison_and_multi_hop_first_and_is_stable() -> None:
    from filinglens.agent.runner import stratified_subset
    from filinglens.evals.dataset import GoldEvidence, QARecord

    def rec(i: int, category: str) -> QARecord:
        return QARecord.model_validate(
            {
                "id": f"q{i:03d}",
                "companies": ["apple", "walmart"] if category == "comparison" else ["apple"],
                "category": category,
                "question": "What is it?",
                "reference_answer": "x",
                "gold_evidence": [
                    GoldEvidence(
                        doc_id="apple_10-K_2026",
                        section="Item 1A",
                        quote="Tariffs on imported goods",
                    )
                ],
                "periods": [
                    {"company": "apple", "fiscal_year": 2026, "period_end": "2026-09-26"},
                    *(
                        [{"company": "walmart", "fiscal_year": 2026, "period_end": "2026-01-31"}]
                        if category == "comparison"
                        else []
                    ),
                ],
                "answerable": category != "unanswerable",
                "difficulty": "easy",
            }
        )

    cats = ["factual"] * 5 + ["comparison"] * 3 + ["multi_hop"] * 3 + ["numeric"] * 3
    records = [rec(i, c) for i, c in enumerate(cats)]
    first = stratified_subset(records, 6)
    assert [r.category for r in first].count("comparison") == 2
    assert [r.category for r in first].count("multi_hop") == 2
    assert {r.id for r in first} == {r.id for r in stratified_subset(records, 6)}


# --- found in the first real run ----------------------------------------------------------


def test_an_area_written_as_a_unit_name_is_read_as_the_area_id() -> None:
    call = json.dumps(
        {
            "calls": [
                {
                    "tool": "search_filings",
                    "args": {"company": "apple", "query": "single source"},
                    "area": "supply/apple/2026",
                }
            ]
        }
    )
    result, _ = ask(ScriptRetriever([APART]), [plan("q1"), call, yes(), qa()])
    assert result.log[0].area == "supply" and result.log[0].ok and result.stop_reason == "covered"


def test_a_section_that_matches_nothing_is_searched_again_in_every_section() -> None:
    from filinglens.agent.tools import SearchFilings

    class SectionPicky:
        def __init__(self) -> None:
            self.calls: list[Any] = []

        def retrieve(self, query: str, **kw: Any) -> Retrieval:
            self.calls.append(kw.get("section"))
            if kw.get("section"):
                return Retrieval([], 0.0)
            return Retrieval([ScoredChunk(chunk=chunk(1), score=0.9)], 0.8)

    picky = SectionPicky()
    box = ToolBox(
        retriever=picky,
        companies=lambda: ["apple"],
        tickers={"apple": "AAPL"},
        periods_of=lambda company: [],
    )
    found = SearchFilings(box)({"company": "apple", "query": "single source", "section": "Item 9"})
    assert found.ok and len(found.chunks) == 1 and "searched all sections" in found.note
    assert picky.calls == ["Item 9", None]


def test_what_a_search_found_is_told_to_the_model_in_the_next_prompt() -> None:
    script = [plan("q1"), act("one"), reflect(), act("two"), reflect(), qa()]
    llm = FakeLLM(script)
    run_agent(
        deps(ScriptRetriever([NEIGHBOURS], best=0.4), llm),
        "question",
        ["apple"],
        "Who supplies Apple?",
    )
    third = str(llm.calls[3]["messages"][-1]["content"])  # type: ignore[index]  # the second act
    assert "best similarity 0.40: not about the topic" in third


def test_the_hard_subset_has_every_multi_hop_and_comparison_question_plus_a_spread_of_simple() -> (
    None
):
    from filinglens.agent.runner import hard_plus_simple

    records = [
        SimpleNamespace(id=f"{c[:2]}{i}", category=c)
        for c in ("factual", "numeric", "unanswerable", "adversarial", "multi_hop", "comparison")
        for i in range(4)
    ]
    picked = hard_plus_simple(records, 8)  # type: ignore[arg-type]
    categories = [r.category for r in picked]
    assert categories.count("multi_hop") == 4 and categories.count("comparison") == 4
    assert [categories.count(c) for c in ("factual", "numeric", "unanswerable", "adversarial")] == [
        2
    ] * 4
    assert picked == sorted(picked, key=lambda r: r.id)
