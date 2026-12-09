"""Answer-quality runner: answer every question with the real pipeline, then judge the answers.

For each record the question is answered by `answer_question` (the same code as the API) and
scored with: faithfulness and correctness (LLM judge), refusal accuracy and citation validity
(no LLM). The citation guard is re-run on the recorded model output to measure `dropped_citations`
and to find numbers that only fail the guard because they sit in a chunk the model did not cite
but that was in the same query's evidence (a data point for the number rule, not a change of it).

Scope: the record's `periods` say which (company, fiscal year) documents the question is about,
and each of them is searched on its own, like in the retrieval evaluation. A user of the API
would pick the company the same way. The score of the real baseline for questions about several
companies is therefore the score with this scoping.
"""

import json
from collections import defaultdict
from collections.abc import Callable, Collection, Sequence
from dataclasses import asdict, dataclass, field, fields
from datetime import UTC, datetime
from pathlib import Path
from statistics import fmean
from typing import Any

import structlog

from filinglens.agent.two_step import (
    PlannedRetriever,
    TwoStepPlanner,
    sub_question_records,
)
from filinglens.core.api_schemas import Mode
from filinglens.core.guards import verify_text
from filinglens.core.interfaces import LLMClient, LLMResponse, Message, Retrieval, Retriever, T
from filinglens.core.llm import (
    BudgetExceededError,
    LLMAccountError,
    LLMInvalidOutputError,
    LLMUnavailableError,
)
from filinglens.core.qa import (
    FACTS_CHUNK_ID,
    INSUFFICIENT,
    PROMPT_VERSION,
    QAOutput,
    answer_question,
    facts_source,
)
from filinglens.evals.dataset import QARecord
from filinglens.evals.evidence import evidence_rows
from filinglens.evals.judges import (
    CORRECTNESS_PROMPT,
    FAITHFULNESS_PROMPT,
    citation_validity,
    judge_correctness,
    judge_faithfulness,
    refusal_outcome,
)
from filinglens.evals.metrics import confidence_interval, standard_error
from filinglens.evals.runner import dataset_sha256, git_state

log = structlog.get_logger()

Scope = tuple[str, int | None]  # (company, fiscal year or None for any year)


def scopes_for(record: QARecord) -> list[Scope]:
    """The documents a question is about, from its `periods` (or its companies, any year)."""
    if record.periods:
        return list(dict.fromkeys((p.company, p.fiscal_year) for p in record.periods))
    return [(company, None) for company in record.companies]


class ScopedRetriever:
    """Retrieves `k` chunks from each scope and remembers the last retrieval for the judge."""

    def __init__(self, inner: Retriever, scopes: Sequence[Scope]) -> None:
        self._inner = inner
        self._scopes = list(scopes)
        self.last: Retrieval | None = None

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
        parts = [
            self._inner.retrieve(query, company=c, k=k, mode=mode, section=section, year=y)
            for c, y in self._scopes
        ]
        self.last = Retrieval(
            [hit for part in parts for hit in part.chunks],
            max((p.best_vector_score for p in parts), default=0.0),
        )
        return self.last


class RecordingLLM:
    """Delegates to an LLMClient and remembers the last structured output the model gave."""

    def __init__(self, inner: LLMClient) -> None:
        self._inner = inner
        self.last_output: QAOutput | None = None
        self.calls = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0

    def complete(self, messages: Sequence[Message], *, model: str | None = None) -> LLMResponse:
        return self._inner.complete(messages, model=model)

    def complete_structured(
        self, messages: Sequence[Message], schema: type[T], *, model: str | None = None
    ) -> tuple[T, LLMResponse]:
        output, response = self._inner.complete_structured(messages, schema, model=model)
        self.calls += 1
        self.prompt_tokens += response.prompt_tokens
        self.completion_tokens += response.completion_tokens
        self.last_output = output if isinstance(output, QAOutput) else self.last_output
        return output, response


@dataclass
class AnswerResult:
    question_id: str
    category: str
    author: str
    answerable: bool
    question: str = ""
    reference: str = ""
    answer: str = ""
    refused: bool = False
    outcome: str = ""
    cited: list[str] = field(default_factory=list)  # "source_label | quote" of kept citations
    model_citations: int = 0
    dropped_citations: int = 0
    drop_reasons: list[str] = field(default_factory=list)
    unsupported_numbers: list[str] = field(default_factory=list)
    # numbers that passed only because an UNCITED chunk of the same evidence has them: the number
    # -> source labels of those chunks (ADR 0006), and the numbers among them that come only from
    # another company or fiscal year than every cited chunk (a possible wrong attribution)
    numbers_from_uncited: dict[str, list[str]] = field(default_factory=dict)
    number_scope_mismatch: list[str] = field(default_factory=list)
    faithfulness: float | None = None
    faithfulness_detail: str = ""
    interpretations: int = 0  # interpretations beyond the evidence (not counted as claims)
    correctness: float | None = None
    correctness_detail: str = ""
    # every chunk retrieved for the question (label, full text, cited or not): what the judge sees
    evidence: list[dict[str, Any]] = field(default_factory=list)
    generator_cost: float = 0.0
    judge_cost: float = 0.0
    error: str = ""
    # the two-step agent only: the sub-questions with the chunk ids each retrieved, whether the
    # rung 1 path was used instead, notes on tags the code dropped or repaired
    sub_questions: list[dict[str, Any]] = field(default_factory=list)
    decomposition_fallback: bool = False
    decomposition_notes: list[str] = field(default_factory=list)
    llm_calls: int = 0  # generator calls for this question (decomposition and synthesis)
    prompt_tokens: int = 0
    completion_tokens: int = 0


def _facts_for(companies: Sequence[str], facts_of: Callable[[str], str] | None) -> str:
    """The <facts> text of the companies of a question, one headed block per company."""
    if facts_of is None:
        return ""
    blocks = [(c, facts_of(c)) for c in companies]
    return "\n".join(f"Company: {c}\n{text}" for c, text in blocks if text)


def answer_one(
    record: QARecord,
    retriever: Retriever,
    generator: LLMClient,
    judge: LLMClient | None,
    *,
    mode: Mode,
    k: int,
    min_relevance: float,
    facts_of: Callable[[str], str] | None = None,
    prompt_version: str | None = None,
    scope_fn: Callable[[str], list[Scope]] | None = None,
    planner: TwoStepPlanner | None = None,
) -> AnswerResult:
    """`scope_fn` derives the retrieval groups from the question text (core/scoping.py); without
    it the periods written in the dataset record are used (an oracle: the product has no such
    information)."""
    scopes = scope_fn(record.question) if scope_fn else scopes_for(record)
    plan = planner.plan(record.question, scopes) if planner else None
    scoped: ScopedRetriever | PlannedRetriever
    if plan:
        scoped = PlannedRetriever(retriever, plan.groups)
        companies = plan.companies
    else:
        scoped = ScopedRetriever(retriever, scopes)
        companies = list(dict.fromkeys(c for c, _ in scopes)) if scope_fn else record.companies
    recorder = RecordingLLM(generator)
    result = AnswerResult(
        record.id,
        record.category,
        record.author,
        record.answerable,
        record.question,
        record.reference_answer,
    )
    facts = _facts_for(companies, facts_of)
    answer, meta = answer_question(
        record.question,
        company=", ".join(companies),
        retriever=scoped,
        llm=recorder,
        mode=mode,
        k=k,
        min_relevance=min_relevance,
        request_id=record.id,
        facts=facts,
        prompt_version=prompt_version,
    )
    result.answer, result.refused = answer.answer, answer.insufficient_evidence
    result.outcome = refusal_outcome(answerable=record.answerable, refused=result.refused)
    result.cited = [f"{c.source_label} | {c.quote}" for c in answer.citations]
    result.generator_cost, result.dropped_citations = meta.cost_usd, meta.dropped_citations
    result.llm_calls = recorder.calls
    result.prompt_tokens, result.completion_tokens = (
        recorder.prompt_tokens,
        recorder.completion_tokens,
    )
    if plan and isinstance(scoped, PlannedRetriever):
        result.generator_cost += plan.cost_usd
        result.llm_calls += plan.calls
        result.prompt_tokens += plan.prompt_tokens
        result.completion_tokens += plan.completion_tokens
        result.sub_questions = sub_question_records(plan, scoped.found)
        result.decomposition_fallback, result.decomposition_notes = plan.fallback, plan.dropped
    hits = scoped.last.chunks if scoped.last else []
    result.evidence = evidence_rows(hits, {c.chunk_id for c in answer.citations})
    output = recorder.last_output
    if output is not None:  # the LLM was called: look at what the guard did with its output
        year = max((h.chunk.year for h in hits), default=0)
        extra = [src] if (src := facts_source(", ".join(companies), facts, year)) else []
        evidence = {h.chunk.chunk_id: h.chunk for h in hits} | {c.chunk_id: c for c in extra}
        checked = verify_text(output.answer, output.citations, evidence, extra, record.question)
        result.model_citations = len(output.citations)
        result.drop_reasons = [d.reason.value for d in checked.dropped]
        result.unsupported_numbers = list(checked.unsupported_numbers)
        cited_scopes = {
            (evidence[c.chunk_id].company, evidence[c.chunk_id].year)
            for c in checked.kept
            if c.chunk_id != FACTS_CHUNK_ID
        }
        for number, chunk_ids in checked.numbers_from_uncited.items():
            result.numbers_from_uncited[number] = [evidence[i].source_label for i in chunk_ids]
            sources = {(evidence[i].company, evidence[i].year) for i in chunk_ids}
            if cited_scopes and not sources & cited_scopes:
                result.number_scope_mismatch.append(number)
    if judge is not None:
        correct = judge_correctness(
            judge, question=record.question, reference=record.reference_answer, answer=result.answer
        )
        result.correctness, result.correctness_detail = correct.score, correct.detail
        result.judge_cost += correct.cost_usd
        if result.answer != INSUFFICIENT and hits:
            # also a refusal in the model's own words: it may state facts, and facts with no
            # cited quote are not faithful (the guard shows such text but strips its citations)
            faithful = judge_faithfulness(
                judge,
                question=record.question,
                answer=result.answer,
                evidence=result.evidence,
                facts=facts,
            )
            result.faithfulness, result.faithfulness_detail = faithful.score, faithful.detail
            result.interpretations = faithful.interpretations
            result.judge_cost += faithful.cost_usd
    return result


def _in_judge(error: BaseException) -> bool:
    """True when the traceback of `error` passes through the judge functions."""
    frame = error.__traceback__
    while frame is not None:
        if frame.tb_frame.f_code.co_name in ("judge_correctness", "judge_faithfulness"):
            return True
        frame = frame.tb_next
    return False


def run_answers(
    records: Sequence[QARecord],
    retriever: Retriever,
    generator: LLMClient,
    judge: LLMClient | None,
    *,
    mode: Mode,
    k: int = 6,
    min_relevance: float = 0.63,
    on_result: Callable[[AnswerResult], None] | None = None,
    facts_of: Callable[[str], str] | None = None,
    skip: Collection[str] = (),
    prompt_version: str | None = None,
    scope_fn: Callable[[str], list[Scope]] | None = None,
    stopped: list[str] | None = None,
    planner: TwoStepPlanner | None = None,
) -> list[AnswerResult]:
    """Answer and judge every record. A provider failure marks that record and goes on; the cost
    cap (BudgetExceededError) stops the run and returns what was finished. Records whose id is in
    `skip` (already done in an earlier part of the same run) are not run again."""
    results: list[AnswerResult] = []
    for record in records:
        if record.id in skip:
            continue
        try:
            result = answer_one(
                record,
                retriever,
                generator,
                judge,
                mode=mode,
                k=k,
                min_relevance=min_relevance,
                facts_of=facts_of,
                prompt_version=prompt_version,
                scope_fn=scope_fn,
                planner=planner,
            )
        except BudgetExceededError as error:
            log.warning("cost_cap_reached", finished=len(results), total=len(records))
            if stopped is not None:
                stopped.append(f"budget: {error}")
            break
        except LLMAccountError as error:  # no credit or a refused key: retrying cannot help
            log.error("account_error", finished=len(results), error=str(error)[:200])
            if stopped is not None:
                stopped.append(f"account: {str(error)[:200]}")
            break
        except (LLMUnavailableError, LLMInvalidOutputError) as error:
            stage = "judge" if _in_judge(error) else "generator"
            result = AnswerResult(
                record.id,
                record.category,
                record.author,
                record.answerable,
                error=f"{stage}: {error}",
            )
        results.append(result)
        if on_result:
            on_result(result)
    return results


# --- journal: one line per finished question, so a crash never loses completed work ----------


def append_result(path: Path, run_id: str, result: AnswerResult) -> None:
    """Add one result to the journal of a run. The line is written and closed at once."""
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps({"run_id": run_id, **asdict(result)}, ensure_ascii=False)
    with path.open("a", encoding="utf-8") as journal:
        journal.write(line + "\n")


def result_from_dict(row: dict[str, Any]) -> AnswerResult:
    known = {f.name for f in fields(AnswerResult)}
    return AnswerResult(**{k: v for k, v in row.items() if k in known})


def load_journal(path: Path, run_id: str | None = None) -> list[AnswerResult]:
    """Results of a journal, the last line of a question winning. A half-written last line (the
    process died while writing) is ignored. With `run_id`, lines of other runs are skipped."""
    latest: dict[str, AnswerResult] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if run_id is not None and row.get("run_id") != run_id:
            continue
        result = result_from_dict(row)
        latest[result.question_id] = result
    return list(latest.values())


def load_previous(path: Path) -> list[AnswerResult]:
    """Results of an earlier part of a run: a journal (.jsonl) or a finished result file (.json)."""
    if path.suffix == ".jsonl":
        return load_journal(path)
    document = json.loads(path.read_text(encoding="utf-8"))
    return [result_from_dict(q) for q in document["questions"]]


# --- why did the system refuse? -----------------------------------------------------------------


def refusal_cause(result: AnswerResult) -> str | None:
    """Which part of the pipeline produced a refusal; None when the result is not a refusal.

    - `relevance`: the best vector score was below MIN_RELEVANCE_SCORE, so the LLM was never called
      (no generator cost).
    - `model`: the LLM itself returned insufficient_evidence; its own words are in the answer.
    - `guard:<rule>`: the LLM answered but the citation guard rejected the answer, and the answer
      was replaced by the standard refusal text. The rule is the reason of the dropped citations
      (`unknown_chunk`, `quote_too_short`, `quote_not_found`), `no_citations` when the model cited
      nothing, or `number` when the citations were fine but a number in the answer has no source.

    The cause is read from fields every result file has, so older result files work as well.
    """
    if result.error or not result.refused:
        return None
    if result.generator_cost == 0:
        return "relevance"
    if result.answer != INSUFFICIENT:
        return "model"
    if result.model_citations == 0:
        return "guard:no_citations"
    if result.model_citations - result.dropped_citations == 0:
        return f"guard:{result.drop_reasons[0]}" if result.drop_reasons else "guard:no_citations"
    return "guard:number"


def is_premise_correction(result: AnswerResult) -> bool:
    """A refusal flag on an answer that did the right thing: the model set insufficient_evidence
    but wrote a substantive reply, and the judge found it at least half right. This happens on
    adversarial questions, where the correct behaviour is to correct the premise or to decline
    the instruction and say what the filing does say."""
    return (
        refusal_cause(result) == "model"
        and result.answerable
        and result.correctness is not None
        and result.correctness >= 0.5
    )


def refusal_breakdown(results: Sequence[AnswerResult]) -> dict[str, Any]:
    """Refusals of answerable questions (the `wrong_refusal` outcome) by cause and by category."""
    by_cause: dict[str, int] = defaultdict(int)
    by_category: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for r in results:
        cause = refusal_cause(r)
        if cause is None or not r.answerable:
            continue
        by_cause[cause] += 1
        by_category[r.category][cause] += 1
    return {
        "by_cause": dict(sorted(by_cause.items())),
        "by_category": {c: dict(sorted(v.items())) for c, v in sorted(by_category.items())},
        "premise_corrections": sorted(r.question_id for r in results if is_premise_correction(r)),
    }


# --- aggregation -----------------------------------------------------------------------------


def _mean(values: Sequence[float | None]) -> float | None:
    real = [v for v in values if v is not None]
    return fmean(real) if real else None


def summarize(results: Sequence[AnswerResult]) -> dict[str, Any]:
    """Metrics of one group of results (the keys are the names used in the result files)."""
    done = [r for r in results if not r.error]
    answerable = [r for r in done if r.answerable]
    unanswerable = [r for r in done if not r.answerable]
    kept = sum(r.model_citations - r.dropped_citations for r in done)
    given = sum(r.model_citations for r in done)
    return {
        "n": len(results),
        "errors": len(results) - len(done),
        "faithfulness": _mean([r.faithfulness for r in done]),
        "correctness": _mean([r.correctness for r in done]),
        # correctness is also reported without the refusals and over answerable questions only,
        # so a system that refuses a lot cannot hide behind (or be blamed through) one number
        "correctness_answered": _mean([r.correctness for r in done if not r.refused]),
        "correctness_answerable": _mean([r.correctness for r in answerable]),
        # share of answers with no unsupported claim (faithfulness exactly 1.0)
        "faithful_answers": _mean(
            [float(r.faithfulness == 1.0) for r in done if r.faithfulness is not None]
        ),
        "refusal_accuracy": _mean([float(r.outcome.startswith("correct")) for r in done]),
        # refusals as counts: the test split has about 3 unanswerable questions, a percentage
        # would claim a precision it does not have (ADR 0010)
        "wrongly_refused": {"count": sum(r.refused for r in answerable), "of": len(answerable)},
        "answered_without_answer": {
            "count": sum(not r.refused for r in unanswerable),
            "of": len(unanswerable),
        },
        "false_refusal_rate": _mean([float(r.refused) for r in answerable]),
        "missed_refusal_rate": _mean([float(not r.refused) for r in unanswerable]),
        "citation_validity": citation_validity(kept, given - kept),
        "dropped_citations_per_answer": _mean([float(r.dropped_citations) for r in done]),
        "answers_with_dropped_citation": _mean([float(r.dropped_citations > 0) for r in done]),
        "answers_failed_on_numbers": sum(1 for r in done if r.unsupported_numbers),
        "answers_with_uncited_numbers": sum(1 for r in done if r.numbers_from_uncited),
        "answers_with_number_scope_mismatch": sum(1 for r in done if r.number_scope_mismatch),
        "answers_with_interpretation_beyond_evidence": sum(1 for r in done if r.interpretations),
        "cost_usd": sum(r.generator_cost + r.judge_cost for r in done),
    }


def _interval_values(results: Sequence[AnswerResult]) -> dict[str, list[float]]:
    """The per-question values behind the headline metrics of one group (errors left out)."""
    done = [r for r in results if not r.error]
    return {
        "faithfulness": [r.faithfulness for r in done if r.faithfulness is not None],
        "faithful_answers": [
            float(r.faithfulness == 1.0) for r in done if r.faithfulness is not None
        ],
        "correctness": [r.correctness for r in done if r.correctness is not None],
        "refusal_accuracy": [float(r.outcome.startswith("correct")) for r in done],
    }


def answer_intervals(results: Sequence[AnswerResult]) -> dict[str, list[float]]:
    """95% interval of each headline metric of one group, as [low, high]."""
    found = {
        name: confidence_interval(values) for name, values in _interval_values(results).items()
    }
    return {
        name: [low, high]
        for name, interval in found.items()
        if interval
        for low, high in [interval]
    }


def aggregate_answers(results: Sequence[AnswerResult]) -> dict[str, Any]:
    groups: dict[str, dict[str, list[AnswerResult]]] = {
        "category": defaultdict(list),
        "author": defaultdict(list),
    }
    for r in results:
        groups["category"][r.category].append(r)
        groups["author"][r.author].append(r)
    return {
        "overall": summarize(results),
        "category": {name: summarize(rows) for name, rows in groups["category"].items()},
        "author": {name: summarize(rows) for name, rows in groups["author"].items()},
        "refusals": refusal_breakdown(results),
        "intervals": {
            "overall": answer_intervals(results),
            "category": {name: answer_intervals(rows) for name, rows in groups["category"].items()},
        },
        "standard_error": {
            "faithfulness": standard_error(
                [r.faithfulness for r in results if r.faithfulness is not None]
            ),
            "correctness": standard_error(
                [r.correctness for r in results if r.correctness is not None]
            ),
        },
    }


# --- versioned result files ------------------------------------------------------------------


def answers_document(
    results: Sequence[AnswerResult],
    *,
    dataset: Path,
    split: str,
    config: dict[str, Any],
    tag: str,
    git: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """`git` is the state when the run STARTED (a long run must not record a later commit)."""
    return {
        "kind": "answers",
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git": git or git_state(),
        "tag": tag,
        "dataset": {"file": dataset.name, "sha256": dataset_sha256(dataset), "split": split},
        "config": {
            **config,
            "qa_prompt": config.get("prompt", PROMPT_VERSION),
            "faithfulness_prompt": FAITHFULNESS_PROMPT,
            "correctness_prompt": CORRECTNESS_PROMPT,
        },
        "metrics": aggregate_answers(results),
        "questions": [asdict(r) for r in results],
    }


_COLUMNS = (
    "faithfulness",
    "correctness",
    "correctness_answered",
    "correctness_answerable",
    "refusal_accuracy",
    "false_refusal_rate",
    "missed_refusal_rate",
    "citation_validity",
    "dropped_citations_per_answer",
)


def _cell(value: float | None) -> str:
    return "-" if value is None else f"{value:.3f}"


_INTERVAL_COLUMNS = ("faithfulness", "faithful_answers", "correctness", "refusal_accuracy")


def _span(value: float | None, interval: Sequence[float] | None) -> str:
    if value is None or interval is None:
        return "-"
    return f"{value:.2f} [{interval[0]:.2f}, {interval[1]:.2f}]"


def _intervals_markdown(metrics: dict[str, Any]) -> list[str]:
    """Value with its 95% interval per group, and the refusals as counts (ADR 0010)."""
    if "intervals" not in metrics:  # a result file from before the intervals
        return []
    overall = metrics["overall"]
    wrong, missed = overall["wrongly_refused"], overall["answered_without_answer"]
    lines = [
        "",
        "95% intervals (Wilson for shares, bootstrap for means; n is small, read them as wide):",
        "",
        "| group | n | " + " | ".join(_INTERVAL_COLUMNS) + " |",
        "|---|---|" + "---|" * len(_INTERVAL_COLUMNS),
    ]
    rows = [("all", overall, metrics["intervals"]["overall"])] + [
        (name, metrics["category"][name], interval)
        for name, interval in metrics["intervals"]["category"].items()
    ]
    for name, row, interval in rows:
        cells = " | ".join(_span(row[c], interval.get(c)) for c in _INTERVAL_COLUMNS)
        lines.append(f"| {name} | {row['n']} | {cells} |")
    lines += [
        "",
        f"Wrongly refused: {wrong['count']} of {wrong['of']} answerable. "
        f"Answered although there is no answer: {missed['count']} of {missed['of']}.",
    ]
    return lines


def answers_markdown(document: dict[str, Any]) -> str:
    cfg, metrics = document["config"], document["metrics"]
    title = (
        f"{document['dataset']['file']} ({document['dataset']['split']}), {cfg['generator']} "
        f"judged by {cfg['judge'] or 'nobody'}, mode {cfg['mode']}, "
        f"commit {document['git']['commit']}"
    )
    header = (
        "| group | n | "
        + " | ".join(_COLUMNS)
        + " | cost USD |\n|---|---|"
        + "---|" * (len(_COLUMNS) + 1)
    )
    lines = [f"### {title}", "", header]
    for part in ("overall", "category", "author"):
        rows = {"all": metrics["overall"]} if part == "overall" else metrics[part]
        for name, row in rows.items():
            cells = " | ".join(_cell(row[c]) for c in _COLUMNS)
            lines.append(f"| {name} | {row['n']} | {cells} | {row['cost_usd']:.3f} |")
    lines += _intervals_markdown(metrics)
    refusals = metrics.get("refusals")
    if refusals and refusals["by_cause"]:
        lines += ["", "Refusals of answerable questions, by cause:", ""]
        lines += [f"- {cause}: {n}" for cause, n in refusals["by_cause"].items()]
        if refusals["premise_corrections"]:
            ids = ", ".join(refusals["premise_corrections"])
            lines.append(
                f"- premise corrections the model flagged as refusals (judge >= 0.5): {ids}"
            )
    return "\n".join(lines) + "\n"
