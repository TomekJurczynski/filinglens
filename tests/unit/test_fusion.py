from datetime import date

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from filinglens.core.schemas import Chunk, ScoredChunk
from filinglens.retrieval.fusion import reciprocal_rank_fusion

K = 60


def chunk(chunk_id: str, text: str | None = None, doc: str = "d") -> Chunk:
    return Chunk(
        chunk_id=chunk_id,
        text=text or f"text of {chunk_id}",
        company="apple",
        doc_id=doc,
        doc_type="10-K",
        year=2025,
        period_end=date(2025, 9, 27),
        location="Item 1A:1",
        section="Item 1A",
        paragraph=1,
        source_label=f"{doc}, Item 1A, para 1",
    )


def ranking(*ids: str) -> list[ScoredChunk]:
    # raw scores are deliberately meaningless: RRF must look at positions only
    return [ScoredChunk(chunk=chunk(i), score=1000.0 - n) for n, i in enumerate(ids)]


def ids(fused: list[ScoredChunk]) -> list[str]:
    return [h.chunk.chunk_id for h in fused]


def test_worked_example_from_the_design() -> None:
    fused = reciprocal_rank_fusion([ranking("x", "y", "z"), ranking("y", "w", "x")], k=K)
    assert ids(fused) == ["y", "x", "w", "z"]
    scores = {h.chunk.chunk_id: h.score for h in fused}
    assert scores["y"] == pytest.approx(1 / 62 + 1 / 61)
    assert scores["x"] == pytest.approx(1 / 61 + 1 / 63)
    assert scores["w"] == pytest.approx(1 / 62)
    assert scores["z"] == pytest.approx(1 / 63)


def test_raw_scores_are_ignored() -> None:
    low = [ScoredChunk(chunk=chunk("a"), score=0.1), ScoredChunk(chunk=chunk("b"), score=0.09)]
    high = [ScoredChunk(chunk=chunk("a"), score=900.0), ScoredChunk(chunk=chunk("b"), score=1.0)]
    assert [h.score for h in reciprocal_rank_fusion([low], K)] == [
        h.score for h in reciprocal_rank_fusion([high], K)
    ]


def test_a_chunk_found_by_both_lists_appears_once_with_the_summed_score() -> None:
    fused = reciprocal_rank_fusion([ranking("a", "b"), ranking("b", "c")], k=K)
    assert ids(fused).count("b") == 1
    assert ids(fused)[0] == "b"


def test_deduplication_is_by_chunk_id_not_by_text() -> None:
    footer_p1 = chunk("p1", text="Apple Inc. | 2025 Form 10-K", doc="d1")
    footer_p2 = chunk("p2", text="Apple Inc. | 2025 Form 10-K", doc="d2")
    fused = reciprocal_rank_fusion(
        [[ScoredChunk(chunk=footer_p1, score=1.0)], [ScoredChunk(chunk=footer_p2, score=1.0)]], K
    )
    assert sorted(ids(fused)) == ["p1", "p2"]
    assert {h.chunk.doc_id for h in fused} == {"d1", "d2"}  # each keeps its own source


def test_only_the_best_rank_in_a_list_counts() -> None:
    fused = reciprocal_rank_fusion([ranking("a", "b", "a")], k=K)
    assert ids(fused) == ["a", "b"]
    assert fused[0].score == pytest.approx(1 / 61)


def test_ties_are_broken_by_lists_then_best_rank_then_id() -> None:
    # "b" and "c" both have rank 2 in one list only: same score. "a" is rank 1 in one list.
    fused = reciprocal_rank_fusion([ranking("a", "c"), ranking("z", "b")], k=K)
    assert ids(fused) == ["a", "z", "b", "c"]  # 1/61 (a, z by id), then 1/62 (b, c by id)


def test_empty_input() -> None:
    assert reciprocal_rank_fusion([], K) == []
    assert reciprocal_rank_fusion([[], []], K) == []


def test_k_must_be_positive() -> None:
    with pytest.raises(ValueError, match="positive"):
        reciprocal_rank_fusion([ranking("a")], k=0)


# small inputs: the properties do not need big ones, and generation stays fast
relaxed = settings(suppress_health_check=[HealthCheck.too_slow])
chunk_ids = st.lists(st.sampled_from(list("abcdefgh")), max_size=6)
lists = st.lists(chunk_ids, max_size=3)


@relaxed
@given(lists)
def test_result_has_unique_ids_sorted_by_descending_score(raw: list[list[str]]) -> None:
    fused = reciprocal_rank_fusion([ranking(*r) for r in raw], K)
    assert len(set(ids(fused))) == len(fused)
    assert {i for r in raw for i in r} == set(ids(fused))
    scores = [h.score for h in fused]
    assert scores == sorted(scores, reverse=True)


@relaxed
@given(lists)
def test_result_does_not_depend_on_the_order_of_the_lists(raw: list[list[str]]) -> None:
    forward = reciprocal_rank_fusion([ranking(*r) for r in raw], K)
    backward = reciprocal_rank_fusion([ranking(*r) for r in reversed(raw)], K)
    assert [(h.chunk.chunk_id, h.score) for h in forward] == [
        (h.chunk.chunk_id, h.score) for h in backward
    ]


@relaxed
@given(lists, chunk_ids)
def test_adding_a_list_never_lowers_a_score(raw: list[list[str]], extra: list[str]) -> None:
    before = {
        h.chunk.chunk_id: h.score for h in reciprocal_rank_fusion([ranking(*r) for r in raw], K)
    }
    after = {
        h.chunk.chunk_id: h.score
        for h in reciprocal_rank_fusion([ranking(*r) for r in [*raw, extra]], K)
    }
    assert all(after[i] >= s for i, s in before.items())


@relaxed
@given(chunk_ids.filter(bool))
def test_a_single_list_keeps_its_order(single: list[str]) -> None:
    expected = list(dict.fromkeys(single))  # first occurrence of each id
    assert ids(reciprocal_rank_fusion([ranking(*single)], K)) == expected


@relaxed
@given(chunk_ids.filter(bool), chunk_ids.filter(bool))
def test_a_chunk_in_both_lists_beats_the_same_rank_in_only_one(a: list[str], b: list[str]) -> None:
    fused = {
        h.chunk.chunk_id: h.score for h in reciprocal_rank_fusion([ranking(*a), ranking(*b)], K)
    }
    for chunk_id in set(a) & set(b):
        ra, rb = a.index(chunk_id) + 1, b.index(chunk_id) + 1
        assert fused[chunk_id] > 1 / (K + min(ra, rb))
