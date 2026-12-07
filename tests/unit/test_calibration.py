from typing import Any

from filinglens.evals.calibration import agreement, pick_sample, read_jsonl, to_scale, write_jsonl


def q(
    qid: str,
    category: str,
    correctness: float | None = 1.0,
    faith: float | None = 1.0,
    error: str = "",
) -> dict[str, Any]:
    return {
        "question_id": qid,
        "category": category,
        "correctness": correctness,
        "faithfulness": faith,
        "error": error,
    }


POOL = [
    q(f"q{i:03d}", c)
    for i, c in enumerate(["factual"] * 10 + ["numeric"] * 10 + ["comparison"] * 2)
]


def test_sample_is_spread_over_categories_and_reproducible() -> None:
    first = pick_sample(POOL, n=6, seed=1)
    assert first == pick_sample(POOL, n=6, seed=1)
    cats = [x["category"] for x in first]
    assert {c: cats.count(c) for c in set(cats)} == {"factual": 2, "numeric": 2, "comparison": 2}


def test_sample_skips_errors_and_unjudged_answers() -> None:
    pool = [
        q("q001", "factual", error="generator: down"),
        q("q002", "factual", correctness=None),
        q("q003", "factual"),
    ]
    assert [x["question_id"] for x in pick_sample(pool, n=5)] == ["q003"]


def test_sample_is_smaller_when_the_pool_is() -> None:
    assert len(pick_sample(POOL[:3], n=30)) == 3


def test_keys_map_to_the_three_levels() -> None:
    assert (to_scale("1"), to_scale("5"), to_scale("0"), to_scale("x")) == (1.0, 0.5, 0.0, None)


def test_agreement_counts_exact_and_near_matches() -> None:
    judged = [
        q("a", "x", 1.0, 1.0),
        q("b", "x", 0.5, 1.0),
        q("c", "x", 0.0, 0.5),
        q("d", "x", 1.0, None),
    ]
    ratings = [
        {"question_id": "a", "correctness": 1.0, "faithful": True},
        {"question_id": "b", "correctness": 1.0, "faithful": True},  # off by 0.5
        {
            "question_id": "c",
            "correctness": 1.0,
            "faithful": False,
        },  # off by 1; judge 0.5 = not faithful
        {"question_id": "d", "correctness": 1.0, "faithful": None},  # a refusal: no faithfulness
    ]
    result = agreement(ratings, judged)
    assert result.n == 4
    assert result.correctness_exact == 0.5  # a and d
    assert result.correctness_within_half == 0.75
    assert (result.faithfulness, result.faithfulness_n) == (1.0, 3)
    assert result.overall == 0.75
    assert any("c correctness" in line for line in result.disagreements)


def test_agreement_on_nothing_is_zero() -> None:
    assert agreement([], []).overall == 0.0


def test_jsonl_roundtrip_and_missing_file(tmp_path) -> None:  # type: ignore[no-untyped-def]
    path = tmp_path / "d" / "r.jsonl"
    assert read_jsonl(path) == []
    write_jsonl(path, [{"a": 1, "b": "ł"}])
    assert read_jsonl(path) == [{"a": 1, "b": "ł"}]


def test_rejudge_scores_again_and_asks_faithfulness_for_everything_but_the_bare_refusal() -> None:
    import json

    from filinglens.core.qa import INSUFFICIENT
    from filinglens.evals.calibration import needs_faithfulness, rejudge
    from tests.fakes import FakeLLM

    stated = {
        "question_id": "q1",
        "question": "Q",
        "reference": "R",
        "cited": [],
        "evidence": [],
        "answer": "A fact.",
    }
    bare = {**stated, "question_id": "q2", "answer": INSUFFICIENT}
    assert needs_faithfulness(stated) and not needs_faithfulness(bare)
    judge = FakeLLM(
        [
            json.dumps({"rationale": "ok", "score": 1}),
            json.dumps({"claims": [{"claim": "a fact", "supported": True}]}),
            json.dumps({"rationale": "refused", "score": 0}),
        ]
    )
    again, cost = rejudge([stated, bare], judge)
    assert again[0]["correctness"] == 1.0 and again[0]["faithfulness"] == 0.0  # no evidence at all
    assert again[1]["correctness"] == 0.0 and again[1]["faithfulness"] is None
    assert cost > 0 and len(judge.calls) == 3


def test_a_new_sample_never_repeats_an_answer_that_was_rated_before() -> None:
    rows = [
        {"question_id": f"q{i:03d}", "category": "numeric", "error": "", "correctness": 1.0}
        for i in range(10)
    ]
    earlier = {"q000", "q001", "q002"}
    sample = pick_sample(rows, n=5, exclude=earlier)
    assert len(sample) == 5 and not {q["question_id"] for q in sample} & earlier


def test_evidence_is_rebuilt_and_the_cited_chunk_is_found_by_label_and_quote() -> None:
    from datetime import date
    from types import SimpleNamespace

    from filinglens.core.interfaces import Retrieval
    from filinglens.core.schemas import Chunk, ScoredChunk
    from filinglens.evals.calibration import attach_evidence

    def chunk(i: int, text: str) -> Chunk:
        return Chunk(
            chunk_id=f"c{i}",
            text=text,
            company="apple",
            doc_id="apple_10-K_2026",
            doc_type="10-K",
            year=2026,
            period_end=date(2026, 9, 26),
            location=f"Item 1A:{i}",
            section="Item 1A",
            paragraph=i,
            source_label=f"apple_10-K_2026, Item 1A, para {i}",
        )

    class Fixed:
        def retrieve(self, query: str, **kw: Any) -> Retrieval:
            hits = [chunk(1, "Tariffs may raise costs."), chunk(2, "Suppliers sit in Asia.")]
            return Retrieval([ScoredChunk(chunk=c, score=0.9) for c in hits], 0.8)

    record = SimpleNamespace(question="What risks?", companies=["apple"], periods=[])
    row = {
        "question_id": "q1",
        "cited": ["apple_10-K_2026, Item 1A, para 2 | Suppliers sit in Asia."],
    }
    gone = {"question_id": "q1", "cited": ["apple_10-K_2026, Item 1A, para 9 | Not any more."]}
    rows, stale = attach_evidence([row, gone], {"q1": record}, Fixed(), mode="hybrid", k=6)  # type: ignore[arg-type]
    assert [r["cited"] for r in rows[0]["evidence"]] == [False, True]
    assert rows[0]["evidence"][1]["text"] == "Suppliers sit in Asia."
    assert stale == ["q1"]  # the second row cites a chunk that is no longer retrieved
