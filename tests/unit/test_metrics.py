import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from filinglens.evals.metrics import (
    QuestionResult,
    aggregate,
    bootstrap_mean_interval,
    confidence_interval,
    hit_at_k,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
    score_question,
    score_ranking,
    standard_error,
    wilson_interval,
)

G1 = frozenset({"a", "b"})
G2 = frozenset({"c"})
EVIDENCE = [G1, G2]
RANKING = ["x", "a", "y", "c", "z"]


def test_worked_example_of_the_design() -> None:
    assert hit_at_k(RANKING, EVIDENCE, 1) == 0.0
    assert hit_at_k(RANKING, EVIDENCE, 2) == 1.0
    assert reciprocal_rank(RANKING, EVIDENCE) == 0.5
    assert recall_at_k(RANKING, EVIDENCE, 2) == 0.5
    assert recall_at_k(RANKING, EVIDENCE, 4) == 1.0
    assert precision_at_k(RANKING, EVIDENCE, 4) == 0.5
    assert precision_at_k(RANKING, EVIDENCE, 5) == 0.4


def test_hit_is_any_chunk_of_any_evidence() -> None:
    assert hit_at_k(["c"], EVIDENCE, 1) == 1.0  # the second evidence is enough
    assert hit_at_k(["b"], EVIDENCE, 1) == 1.0  # any chunk of a gold set is enough


def test_recall_counts_evidence_entries_not_chunks() -> None:
    # both chunks of the first quote are retrieved: still one of two pieces of evidence
    assert recall_at_k(["a", "b"], EVIDENCE, 2) == 0.5


def test_mrr_uses_the_whole_ranking_and_is_zero_without_a_hit() -> None:
    assert reciprocal_rank(["x", "y", "z", "w", "c"], EVIDENCE) == 1 / 5
    assert reciprocal_rank(["x", "y"], EVIDENCE) == 0.0
    assert reciprocal_rank([], EVIDENCE) == 0.0


def test_a_duplicated_chunk_counts_once_at_its_first_position() -> None:
    assert reciprocal_rank(["x", "a", "a", "c"], EVIDENCE) == 0.5
    assert precision_at_k(["a", "a", "a"], EVIDENCE, 3) == 1 / 3
    assert recall_at_k(["a", "a", "c"], EVIDENCE, 2) == 1.0  # duplicates go first: top 2 = a, c


def test_k_larger_than_the_ranking_and_an_empty_ranking() -> None:
    assert hit_at_k(["a"], EVIDENCE, 10) == 1.0
    assert precision_at_k(["a"], EVIDENCE, 10) == 0.1  # empty slots count against it
    assert hit_at_k([], EVIDENCE, 5) == 0.0
    assert recall_at_k([], EVIDENCE, 5) == 0.0
    assert precision_at_k([], EVIDENCE, 5) == 0.0


def test_invalid_arguments() -> None:
    for function in (hit_at_k, recall_at_k, precision_at_k):
        with pytest.raises(ValueError, match="k must be positive"):
            function(RANKING, EVIDENCE, 0)
    with pytest.raises(ValueError, match="at least one evidence"):
        recall_at_k(RANKING, [], 3)
    with pytest.raises(ValueError, match="no retrieval score"):
        score_question({}, {})


def test_perfect_ranking() -> None:
    scores = score_ranking(["a", "c", "b"], EVIDENCE)
    assert scores["mrr"] == 1.0
    assert scores["hit@1"] == 1.0
    assert scores["recall@3"] == 1.0


# --- document groups -------------------------------------------------------------------------


def test_question_score_is_the_mean_over_document_groups() -> None:
    evidence = {"wmt": [frozenset({"w1"})], "cost": [frozenset({"c1"})]}
    rankings = {"wmt": ["w1", "x"], "cost": ["x", "y", "c1"]}  # Walmart hit at 1, Costco at 3
    question, groups = score_question(rankings, evidence, ks=(1, 3))
    assert groups["wmt"]["hit@1"] == 1.0 and groups["cost"]["hit@1"] == 0.0
    assert question["hit@1"] == 0.5
    assert question["hit@3"] == 1.0
    assert question["mrr"] == (1 + 1 / 3) / 2
    assert question["recall@1"] == 0.5


def test_a_strong_group_cannot_hide_a_miss_in_the_other() -> None:
    evidence = {"wmt": [frozenset({"w1"})], "cost": [frozenset({"c1"})]}
    # one merged list would score Hit@1 = 1 here; per group the Costco miss is visible
    question, _ = score_question({"wmt": ["w1"], "cost": ["zzz"]}, evidence, ks=(1,))
    assert question["hit@1"] == 0.5


def test_a_group_without_a_ranking_scores_zero() -> None:
    question, groups = score_question({}, {"wmt": [frozenset({"w1"})]}, ks=(1,))
    assert question["hit@1"] == 0.0 and groups["wmt"]["mrr"] == 0.0


# --- aggregates ------------------------------------------------------------------------------


def result(qid: str, category: str, author: str, hit: float) -> QuestionResult:
    return QuestionResult(qid, category, author, score_ranking(["a"] if hit else ["z"], [G1], (1,)))


def test_aggregate_overall_per_category_and_per_author_with_n() -> None:
    results = [
        result("q1", "factual", "owner", 1),
        result("q2", "factual", "external", 0),
        result("q3", "numeric", "external", 1),
    ]
    summary = aggregate(results)
    assert summary["overall"]["all"].n == 3
    assert summary["overall"]["all"].means["hit@1"] == pytest.approx(2 / 3)
    assert summary["category"]["factual"].n == 2
    assert summary["category"]["factual"].means["hit@1"] == 0.5
    assert summary["category"]["numeric"].means["hit@1"] == 1.0
    assert summary["author"]["external"].n == 2
    assert summary["author"]["external"].means["hit@1"] == 0.5
    assert summary["author"]["owner"].means["hit@1"] == 1.0


def test_aggregate_of_nothing_has_n_zero() -> None:
    assert aggregate([])["overall"]["all"].n == 0


def test_standard_error() -> None:
    assert standard_error([1.0]) == 0.0
    assert standard_error([0.0, 1.0, 0.0, 1.0]) == pytest.approx(0.2886751, rel=1e-5)


def test_wilson_interval_matches_the_textbook_values() -> None:
    low, high = wilson_interval(2, 3)  # "2 of 3": very wide
    assert (low, high) == pytest.approx((0.2077, 0.9385), abs=1e-3)
    low, high = wilson_interval(10, 20)
    assert (low, high) == pytest.approx((0.2993, 0.7007), abs=1e-3)


def test_wilson_interval_stays_inside_zero_and_one_at_the_edges() -> None:
    assert wilson_interval(0, 20)[0] == 0.0
    assert wilson_interval(20, 20)[1] == 1.0
    assert 0.8 < wilson_interval(20, 20)[0] < 1.0  # not collapsed to a point
    assert wilson_interval(0, 0) == (0.0, 1.0)  # no data: no information


def test_wilson_interval_rejects_impossible_counts() -> None:
    with pytest.raises(ValueError):
        wilson_interval(4, 3)


def test_bootstrap_interval_is_repeatable_and_contains_the_mean() -> None:
    values = [1.0, 0.5, 0.0, 1.0, 0.5, 1.0, 0.0, 0.5, 1.0, 1.0]
    first = bootstrap_mean_interval(values)
    assert first == bootstrap_mean_interval(values)  # fixed seed: the same numbers every time
    assert first[0] <= sum(values) / len(values) <= first[1]
    assert 0.0 <= first[0] < first[1] <= 1.0


def test_bootstrap_interval_of_identical_values_is_a_point() -> None:
    assert bootstrap_mean_interval([0.5, 0.5, 0.5]) == (0.5, 0.5)


def test_bootstrap_interval_narrows_with_more_questions() -> None:
    small = [0.0, 1.0] * 5
    large = [0.0, 1.0] * 50
    width = lambda v: bootstrap_mean_interval(v)[1] - bootstrap_mean_interval(v)[0]  # noqa: E731
    assert width(large) < width(small)


def test_the_interval_method_follows_the_values() -> None:
    assert confidence_interval([1.0, 1.0, 0.0]) == wilson_interval(2, 3)  # all 0 or 1
    values = [1.0, 0.5, 0.0]
    assert confidence_interval(values) == bootstrap_mean_interval(values)
    assert confidence_interval([]) is None


# --- properties ------------------------------------------------------------------------------

ids = st.sampled_from(list("abcdefgh"))
rankings = st.lists(ids, max_size=10)
gold_sets = st.lists(st.frozensets(ids, min_size=1, max_size=3), min_size=1, max_size=3)
relaxed = settings(suppress_health_check=[HealthCheck.too_slow])


@relaxed
@given(rankings, gold_sets)
def test_all_metrics_are_between_zero_and_one(
    ranking: list[str], evidence: list[frozenset[str]]
) -> None:
    for value in score_ranking(ranking, evidence).values.values():
        assert 0.0 <= value <= 1.0


@relaxed
@given(rankings, gold_sets)
def test_hit_and_recall_never_decrease_with_k(
    ranking: list[str], evidence: list[frozenset[str]]
) -> None:
    hits = [hit_at_k(ranking, evidence, k) for k in range(1, 12)]
    recalls = [recall_at_k(ranking, evidence, k) for k in range(1, 12)]
    assert hits == sorted(hits)
    assert recalls == sorted(recalls)


@relaxed
@given(rankings, gold_sets)
def test_hit_is_one_exactly_when_recall_is_positive(
    ranking: list[str], evidence: list[frozenset[str]]
) -> None:
    for k in (1, 3, 6):
        assert (hit_at_k(ranking, evidence, k) == 1.0) == (recall_at_k(ranking, evidence, k) > 0)


@relaxed
@given(rankings, gold_sets)
def test_mrr_is_at_least_one_over_the_hit_position(
    ranking: list[str], evidence: list[frozenset[str]]
) -> None:
    rr = reciprocal_rank(ranking, evidence)
    for k in range(1, 12):
        if hit_at_k(ranking, evidence, k) == 1.0:
            assert rr >= 1 / k
            break
    else:
        assert rr == 0.0


@relaxed
@given(gold_sets)
def test_a_ranking_that_starts_with_gold_chunks_is_perfect(evidence: list[frozenset[str]]) -> None:
    ranking = [sorted(gold)[0] for gold in evidence]
    assert reciprocal_rank(ranking, evidence) == 1.0
    assert hit_at_k(ranking, evidence, 1) == 1.0
    assert recall_at_k(ranking, evidence, len(ranking)) == 1.0
