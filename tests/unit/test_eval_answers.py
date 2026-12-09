import json
from dataclasses import asdict
from datetime import date
from pathlib import Path

import pytest

from filinglens.core.interfaces import Retrieval
from filinglens.core.llm import BudgetExceededError
from filinglens.core.qa import INSUFFICIENT
from filinglens.core.schemas import Chunk, ScoredChunk
from filinglens.evals.answers import (
    AnswerResult,
    ScopedRetriever,
    aggregate_answers,
    answers_document,
    answers_markdown,
    append_result,
    load_journal,
    load_previous,
    refusal_breakdown,
    refusal_cause,
    run_answers,
    scopes_for,
    summarize,
)
from filinglens.evals.dataset import GoldEvidence, QARecord
from tests.fakes import FakeLLM

TEXT_W = "Tariffs on imported goods cost Walmart $1,200 million in fiscal 2026."
TEXT_W2 = "Walmart also reported net sales of $713,163 million."


def chunk(chunk_id: str, text: str, company: str = "walmart") -> Chunk:
    return Chunk(
        chunk_id=chunk_id,
        text=text,
        company=company,
        doc_id=f"{company}_10-K_2026",
        doc_type="10-K",
        year=2026,
        period_end=date(2026, 1, 31),
        location="Item 7:1",
        section="Item 7",
        paragraph=1,
        source_label=f"{company}_10-K_2026, Item 7, para 1",
    )


CHUNKS = {
    "w1": chunk("w1", TEXT_W),
    "w2": chunk("w2", TEXT_W2),
    "c1": chunk("c1", "Costco paid tariffs.", "costco"),
}


class StubRetriever:
    def __init__(self, best: float = 0.9) -> None:
        self.best = best
        self.calls: list[tuple[str, int | None, int]] = []

    def retrieve(self, query: str, **kw: object) -> Retrieval:
        company = str(kw["company"])
        self.calls.append((company, kw.get("year"), kw["k"]))  # type: ignore[arg-type]
        hits = [c for c in CHUNKS.values() if c.company == company]
        return Retrieval([ScoredChunk(chunk=c, score=1.0) for c in hits], self.best)


def record(**over: object) -> QARecord:
    base: dict[str, object] = {
        "id": "q101",
        "companies": ["walmart"],
        "category": "numeric",
        "question": "What did tariffs cost Walmart?",
        "reference_answer": "$1,200 million.",
        "gold_evidence": [
            GoldEvidence(
                doc_id="walmart_10-K_2026", section="Item 7", quote="Tariffs on imported goods"
            )
        ],
        "periods": [{"company": "walmart", "fiscal_year": 2026, "period_end": "2026-01-31"}],
        "answerable": True,
        "difficulty": "easy",
    }
    return QARecord.model_validate({**base, **over})


def gen(answer: str, cites: list[tuple[str, str]], insufficient: bool = False) -> str:
    return json.dumps(
        {
            "answer": answer,
            "citations": [{"chunk_id": i, "quote": q} for i, q in cites],
            "insufficient_evidence": insufficient,
        }
    )


GOOD = gen("Tariffs cost $1,200 million.", [("w1", "Tariffs on imported goods cost Walmart")])
JUDGE_OK = [
    json.dumps({"rationale": "same", "score": 1}),
    json.dumps({"claims": [{"claim": "c", "supported": True}]}),
]


def test_scopes_come_from_periods_then_companies() -> None:
    two = record(
        companies=["walmart", "costco"],
        periods=[
            {"company": "walmart", "fiscal_year": 2026},
            {"company": "costco", "fiscal_year": 2026},
        ],
    )
    assert scopes_for(two) == [("walmart", 2026), ("costco", 2026)]
    assert scopes_for(record(periods=[])) == [("walmart", None)]


def test_every_scope_is_searched_on_its_own() -> None:
    stub = StubRetriever()
    scoped = ScopedRetriever(stub, [("walmart", 2026), ("costco", 2025)])
    found = scoped.retrieve("q", company="ignored", k=6, mode="hybrid_rerank")
    assert stub.calls == [("walmart", 2026, 6), ("costco", 2025, 6)]
    assert {h.chunk.chunk_id for h in found.chunks} == {"w1", "w2", "c1"}
    assert scoped.last is found


def test_a_good_answer_is_scored_end_to_end() -> None:
    [result] = run_answers(
        [record()], StubRetriever(), FakeLLM([GOOD]), FakeLLM(JUDGE_OK), mode="vector"
    )
    assert (result.outcome, result.refused, result.dropped_citations) == (
        "correct_answer",
        False,
        0,
    )
    assert (result.correctness, result.faithfulness) == (1, 1.0)
    assert result.cited and result.model_citations == 1
    assert result.generator_cost == pytest.approx(0.001) and result.judge_cost == pytest.approx(
        0.002
    )


def test_a_dropped_citation_is_counted_with_its_reason() -> None:
    bad = gen(
        "Tariffs cost $1,200 million.",
        [("w1", "Tariffs on imported goods cost Walmart"), ("w1", "a sentence that is nowhere")],
    )
    [result] = run_answers([record()], StubRetriever(), FakeLLM([bad]), None, mode="vector")
    assert (result.model_citations, result.dropped_citations) == (2, 1)
    assert result.drop_reasons == ["quote_not_found"]
    assert result.correctness is None  # no judge was given


def test_number_in_an_uncited_chunk_of_the_same_evidence_passes_and_is_reported() -> None:
    answer = gen(
        "Tariffs cost $1,200 million of $713,163 million sales.",
        [("w1", "Tariffs on imported goods cost Walmart")],
    )
    [result] = run_answers([record()], StubRetriever(), FakeLLM([answer]), None, mode="vector")
    assert result.refused is False  # 713,163 is in w2, which was retrieved for this query
    assert result.unsupported_numbers == []
    assert result.numbers_from_uncited == {"713163": ["walmart_10-K_2026, Item 7, para 1"]}
    assert result.number_scope_mismatch == []  # same company and year as the cited chunk
    assert summarize([result])["answers_with_uncited_numbers"] == 1


def test_a_number_that_only_another_company_has_is_flagged_as_a_scope_mismatch() -> None:
    answer = gen("Costco paid 77 million.", [("w1", "Tariffs on imported goods cost Walmart")])
    chunks = {**CHUNKS, "c2": chunk("c2", "Costco paid 77 million in tariffs.", "costco")}

    class Both(StubRetriever):
        def retrieve(self, query: str, **kw: object) -> Retrieval:
            return Retrieval([ScoredChunk(chunk=c, score=1.0) for c in chunks.values()], 0.9)

    [result] = run_answers([record()], Both(), FakeLLM([answer]), None, mode="vector")
    assert result.refused is False and result.number_scope_mismatch == ["77"]


def test_a_made_up_number_is_not_rescued() -> None:
    answer = gen("Tariffs cost $9,999 million.", [("w1", "Tariffs on imported goods cost Walmart")])
    [result] = run_answers([record()], StubRetriever(), FakeLLM([answer]), None, mode="vector")
    assert result.unsupported_numbers == ["9999"] and result.numbers_from_uncited == {}
    assert result.refused is True


def test_refusing_an_unanswerable_question_is_correct_and_has_no_faithfulness_score() -> None:
    refusal = gen("Not in the excerpts.", [], insufficient=True)
    unanswerable = record(answerable=False, gold_evidence=[], category="unanswerable")
    judge = FakeLLM(
        [json.dumps({"rationale": "says unavailable", "score": 1}), json.dumps({"claims": []})]
    )
    [result] = run_answers(
        [unanswerable], StubRetriever(), FakeLLM([refusal]), judge, mode="vector"
    )
    assert result.outcome == "correct_refusal" and result.faithfulness is None  # no claims


def test_a_refusal_that_states_facts_without_a_citation_becomes_the_standard_text() -> None:
    flagged = gen(
        "Walmart's sales rose 5%.", [("w1", "Tariffs on imported goods")], insufficient=True
    )
    judge = FakeLLM([json.dumps({"rationale": "refused", "score": 0})])
    [result] = run_answers([record()], StubRetriever(), FakeLLM([flagged]), judge, mode="vector")
    # the refusal went through the full guard (ADR 0007): the number 5 has no source
    assert result.refused and result.answer == INSUFFICIENT and result.cited == []
    assert result.faithfulness is None and len(judge.calls) == 1  # only correctness


def test_the_bare_standard_refusal_is_not_judged_for_faithfulness() -> None:
    judge = FakeLLM([json.dumps({"rationale": "refused", "score": 0})])
    [result] = run_answers([record()], StubRetriever(best=0.4), FakeLLM([]), judge, mode="vector")
    assert result.faithfulness is None and len(judge.calls) == 1  # only correctness


def test_low_relevance_refuses_without_calling_the_generator() -> None:
    generator = FakeLLM([])
    [result] = run_answers([record()], StubRetriever(best=0.4), generator, None, mode="vector")
    assert result.refused and result.outcome == "wrong_refusal" and generator.calls == []


def test_the_cost_cap_stops_the_run_and_keeps_finished_results() -> None:
    generator = FakeLLM([GOOD, GOOD, GOOD])
    generator.max_cost_usd = 0.0015  # two calls fit, the third is refused
    records = [record(id=f"q10{i}") for i in range(3)]
    results = run_answers(records, StubRetriever(), generator, None, mode="vector")
    assert [r.question_id for r in results] == ["q100", "q101"]
    with pytest.raises(BudgetExceededError):
        generator.complete([])


def test_a_provider_failure_marks_one_record_and_the_run_goes_on() -> None:
    generator = FakeLLM(["not json", "still not json", GOOD])
    records = [record(id="q100"), record(id="q101")]
    results = run_answers(records, StubRetriever(), generator, None, mode="vector")
    assert results[0].error and not results[1].error


def test_summary_pools_citations_and_splits_refusal_errors() -> None:
    ok = run_answers([record()], StubRetriever(), FakeLLM([GOOD]), None, mode="vector")
    missed = run_answers(
        [record(id="q102", answerable=False, gold_evidence=[], category="unanswerable")],
        StubRetriever(),
        FakeLLM([GOOD]),
        None,
        mode="vector",
    )
    summary = summarize(ok + missed)
    assert summary["refusal_accuracy"] == 0.5
    assert summary["missed_refusal_rate"] == 1.0 and summary["false_refusal_rate"] == 0.0
    assert summary["citation_validity"] == 1.0


def test_a_model_quote_longer_than_300_characters_is_cut_not_rejected() -> None:
    from filinglens.core.qa import QAOutput

    long_quote = "Tariffs on imported goods cost Walmart " + "x" * 400
    output = QAOutput.model_validate_json(gen("a", [("w1", long_quote)]))
    assert len(output.citations[0].quote) == 300
    assert long_quote.startswith(output.citations[0].quote)  # still a verbatim prefix


def test_facts_reach_the_prompt_the_guard_and_the_faithfulness_judge() -> None:
    answer = gen("Revenue was 888,000 million.", [("w1", "Tariffs on imported goods cost Walmart")])
    generator, judge = FakeLLM([answer]), FakeLLM(JUDGE_OK)
    facts = {"walmart": "- revenue (Revenues), FY2026: 888,000 USD millions"}
    [result] = run_answers(
        [record()],
        StubRetriever(),
        generator,
        judge,
        mode="vector",
        facts_of=lambda company: facts.get(company, ""),
    )
    prompt = generator.calls[0]["messages"][-1]["content"]  # type: ignore[index]
    assert "Company: walmart" in prompt and "888,000 USD millions" in prompt
    assert result.refused is False and result.unsupported_numbers == []  # the guard saw the facts
    judged = judge.calls[1]["messages"][-1]["content"]  # type: ignore[index]  # faithfulness call
    assert "<facts>" in judged and "888,000" in judged


def test_without_facts_a_number_that_no_chunk_has_fails_the_number_rule() -> None:
    answer = gen("Revenue was 888,000 million.", [("w1", "Tariffs on imported goods cost Walmart")])
    [result] = run_answers([record()], StubRetriever(), FakeLLM([answer]), None, mode="vector")
    assert result.refused is True and result.unsupported_numbers == ["888000"]


# --- journal and resume ----------------------------------------------------------------------


def test_each_result_is_appended_to_the_journal_as_it_finishes(tmp_path: Path) -> None:
    journal = tmp_path / "journals" / "r1.jsonl"
    records = [record(id="q100"), record(id="q101")]
    seen: list[int] = []

    def on_result(result: AnswerResult) -> None:
        append_result(journal, "r1", result)
        seen.append(len(journal.read_text(encoding="utf-8").splitlines()))

    run_answers(
        records, StubRetriever(), FakeLLM([GOOD, GOOD]), None, mode="vector", on_result=on_result
    )
    assert seen == [1, 2]  # the line is on disk before the next question starts
    assert json.loads(journal.read_text(encoding="utf-8").splitlines()[0])["run_id"] == "r1"
    assert [r.question_id for r in load_journal(journal)] == ["q100", "q101"]


def test_a_torn_last_line_and_other_runs_are_ignored_and_the_last_line_wins(
    tmp_path: Path,
) -> None:
    journal = tmp_path / "r1.jsonl"
    failed = AnswerResult("q100", "numeric", "owner", True, error="generator: LLM down")
    [good] = run_answers([record(id="q100")], StubRetriever(), FakeLLM([GOOD]), None, mode="vector")
    append_result(journal, "r1", failed)
    append_result(journal, "r1", good)  # a rerun of the same question
    append_result(journal, "other", AnswerResult("q999", "numeric", "owner", True))
    with journal.open("a", encoding="utf-8") as handle:
        handle.write('{"run_id": "r1", "question_id": "q1')  # the process died here
    loaded = load_journal(journal, "r1")
    assert [r.question_id for r in loaded] == ["q100"] and not loaded[0].error


def test_skipped_questions_are_not_run_again() -> None:
    generator = FakeLLM([GOOD])
    records = [record(id="q100"), record(id="q101")]
    results = run_answers(records, StubRetriever(), generator, None, mode="vector", skip={"q100"})
    assert [r.question_id for r in results] == ["q101"] and len(generator.calls) == 1


def test_a_result_file_can_seed_a_resumed_run(tmp_path: Path) -> None:
    [good] = run_answers([record(id="q100")], StubRetriever(), FakeLLM([GOOD]), None, mode="vector")
    failed = AnswerResult("q101", "numeric", "owner", True, error="generator: LLM down")
    path = tmp_path / "result.json"
    path.write_text(json.dumps({"questions": [asdict(good), asdict(failed)]}), encoding="utf-8")
    previous = load_previous(path)
    assert [(r.question_id, bool(r.error)) for r in previous] == [("q100", False), ("q101", True)]


# --- why was it refused? ---------------------------------------------------------------------


def refused(**over: object) -> AnswerResult:
    base: dict[str, object] = {
        "question_id": "q1",
        "category": "numeric",
        "author": "external",
        "answerable": True,
        "refused": True,
        "outcome": "wrong_refusal",
        "answer": INSUFFICIENT,
        "generator_cost": 0.001,
    }
    return AnswerResult(**{**base, **over})  # type: ignore[arg-type]


def test_a_refusal_below_the_relevance_threshold_never_called_the_model() -> None:
    assert refusal_cause(refused(generator_cost=0.0)) == "relevance"


def test_a_refusal_in_the_models_own_words_is_a_model_refusal() -> None:
    assert refusal_cause(refused(answer="Insufficient evidence to determine this.")) == "model"


def test_the_guard_refusals_are_named_after_the_rule_that_failed() -> None:
    nothing = refused(model_citations=0)
    quote = refused(model_citations=2, dropped_citations=2, drop_reasons=["quote_not_found"] * 2)
    unknown = refused(model_citations=1, dropped_citations=1, drop_reasons=["unknown_chunk"])
    number = refused(model_citations=2, dropped_citations=1, unsupported_numbers=["75"])
    assert refusal_cause(nothing) == "guard:no_citations"
    assert refusal_cause(quote) == "guard:quote_not_found"
    assert refusal_cause(unknown) == "guard:unknown_chunk"
    assert refusal_cause(number) == "guard:number"


def test_an_answer_or_an_error_has_no_refusal_cause() -> None:
    assert refusal_cause(refused(refused=False, outcome="correct_answer")) is None
    assert refusal_cause(refused(error="generator: LLM down")) is None


def test_breakdown_counts_answerable_refusals_and_finds_premise_corrections() -> None:
    corrected = refused(
        question_id="q74",
        category="adversarial",
        answer="The filings show several lawsuits, so we cannot say zero exposure.",
        correctness=0.5,
    )
    bare = refused(
        question_id="q29", category="adversarial", answer="Insufficient.", correctness=0.0
    )
    unanswerable = refused(
        question_id="q59", answerable=False, outcome="correct_refusal", generator_cost=0.0
    )
    summary = refusal_breakdown([corrected, bare, unanswerable, refused(question_id="q2")])
    assert summary["by_cause"] == {"guard:no_citations": 1, "model": 2}
    assert summary["by_category"]["adversarial"] == {"model": 2}
    assert summary["premise_corrections"] == ["q74"]


def test_correctness_is_also_reported_without_refusals_and_over_answerable_questions() -> None:
    answered = AnswerResult("q1", "numeric", "external", True, outcome="correct_answer")
    answered.correctness = 1.0
    refused_wrongly = AnswerResult(
        "q2", "numeric", "external", True, refused=True, outcome="wrong_refusal"
    )
    refused_wrongly.correctness = 0.0
    refused_rightly = AnswerResult(
        "q3", "unanswerable", "external", False, refused=True, outcome="correct_refusal"
    )
    refused_rightly.correctness = 1.0
    summary = summarize([answered, refused_wrongly, refused_rightly])
    assert summary["correctness"] == pytest.approx(2 / 3)  # everything, refusals included
    assert summary["correctness_answered"] == 1.0  # only the question that was answered
    assert summary["correctness_answerable"] == 0.5  # q1 and q2, the answerable ones


def test_a_chosen_prompt_version_reaches_the_generator_and_the_result_file(tmp_path: Path) -> None:
    from filinglens.evals.answers import answers_document

    generator = FakeLLM([GOOD])
    [result] = run_answers(
        [record()], StubRetriever(), generator, None, mode="vector", prompt_version="qa_v3"
    )
    prompt = generator.calls[0]["messages"][-1]["content"]  # type: ignore[index]
    assert "When the question rests on a false premise" in prompt
    dataset = tmp_path / "d.jsonl"
    dataset.write_text("{}\n", encoding="utf-8")
    document = answers_document(
        [result], dataset=dataset, split="dev", config={"prompt": "qa_v3"}, tag=""
    )
    assert document["config"]["qa_prompt"] == "qa_v3"


def test_a_scope_function_replaces_the_periods_of_the_record() -> None:
    retriever = StubRetriever()
    seen: list[str] = []

    def scope_fn(question: str) -> list[tuple[str, int | None]]:
        seen.append(question)
        return [("walmart", 2025), ("walmart", 2026)]  # not the record's one period

    rec = record(periods=[{"company": "walmart", "fiscal_year": 2026, "period_end": "2026-01-31"}])
    run_answers([rec], retriever, FakeLLM([GOOD]), None, mode="vector", scope_fn=scope_fn)
    assert seen == ["What did tariffs cost Walmart?"]
    assert [(c, y) for c, y, _ in retriever.calls] == [("walmart", 2025), ("walmart", 2026)]


def _scored(qid: str, category: str, answerable: bool, **kw: object) -> AnswerResult:
    result = AnswerResult(qid, category, "external", answerable)
    for name, value in kw.items():
        setattr(result, name, value)
    return result


def test_refusals_are_reported_as_counts_and_faithful_answers_as_a_share() -> None:
    results = [
        _scored("q1", "numeric", True, faithfulness=1.0, correctness=1.0),
        _scored("q2", "numeric", True, faithfulness=0.5, correctness=0.5),
        _scored("q3", "numeric", True, refused=True, correctness=0.0, outcome="wrong_refusal"),
        _scored("q4", "unanswerable", False, refused=True, outcome="correct_refusal"),
        _scored("q5", "unanswerable", False, faithfulness=1.0, outcome="missed_refusal"),
    ]
    summary = summarize(results)
    assert summary["wrongly_refused"] == {"count": 1, "of": 3}
    assert summary["answered_without_answer"] == {"count": 1, "of": 2}
    assert summary["faithful_answers"] == pytest.approx(2 / 3)  # q1, q5 of the 3 with a score


def test_intervals_come_with_the_overall_and_every_category_numbers() -> None:
    results = [
        _scored("q1", "numeric", True, faithfulness=1.0, correctness=1.0, outcome="correct_answer"),
        _scored("q2", "numeric", True, faithfulness=0.5, correctness=0.5, outcome="correct_answer"),
        _scored("q3", "unanswerable", False, refused=True, outcome="correct_refusal"),
    ]
    metrics = aggregate_answers(results)
    overall = metrics["intervals"]["overall"]
    assert set(overall) >= {"faithfulness", "correctness", "faithful_answers", "refusal_accuracy"}
    low, high = overall["refusal_accuracy"]  # 3 of 3 correct: a Wilson interval, not a point
    assert 0.4 < low < 1.0 and high == 1.0
    low, high = overall["correctness"]
    assert low <= 0.75 <= high  # the mean of 1.0, 0.5 (refusals have no correctness here)
    assert "numeric" in metrics["intervals"]["category"]


def test_the_markdown_shows_intervals_and_refusal_counts() -> None:
    results = [
        _scored("q1", "numeric", True, faithfulness=1.0, correctness=1.0, outcome="correct_answer"),
        _scored("q2", "unanswerable", False, refused=True, outcome="correct_refusal"),
    ]
    document = answers_document(
        results,
        dataset=Path("evals/datasets/qa_v1.jsonl"),
        split="test",
        config={"generator": "g", "judge": "j", "mode": "hybrid_rerank"},
        tag="t",
        git={"commit": "abc", "dirty": False},
    )
    text = answers_markdown(document)
    assert "95% intervals" in text and "| numeric | 1 |" in text
    assert "Wrongly refused: 0 of 1 answerable." in text
    assert "Answered although there is no answer: 0 of 1." in text
