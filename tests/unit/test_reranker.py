import os
from datetime import date

import pytest

from filinglens.core.schemas import Chunk, ScoredChunk
from filinglens.retrieval.reranker import CrossEncoderReranker, Reranker, rerank
from tests.fakes import FakeReranker


def hit(chunk_id: str, text: str) -> ScoredChunk:
    chunk = Chunk(
        chunk_id=chunk_id,
        text=text,
        company="apple",
        doc_id="d",
        doc_type="10-K",
        year=2025,
        period_end=date(2025, 9, 27),
        location="Item 1:1",
        section="Item 1",
        paragraph=1,
        source_label="d, Item 1, para 1",
    )
    return ScoredChunk(chunk=chunk, score=0.03)


def test_fake_and_real_reranker_satisfy_the_protocol() -> None:
    assert isinstance(FakeReranker(), Reranker)
    assert isinstance(CrossEncoderReranker("org/model", "abc"), Reranker)


def test_rerank_orders_by_the_reranker_score_and_cuts_to_top_k() -> None:
    candidates = [hit("a", "apples"), hit("b", "supply chain risk"), hit("c", "supply risk")]
    result = rerank("supply chain risk", candidates, FakeReranker(), top_k=2)
    assert [h.chunk.chunk_id for h in result] == ["b", "c"]
    assert [h.score for h in result] == [3.0, 2.0]


def test_equal_scores_keep_the_incoming_order() -> None:
    candidates = [hit("x", "none"), hit("y", "none"), hit("z", "none")]
    result = rerank("query", candidates, FakeReranker(), top_k=3)
    assert [h.chunk.chunk_id for h in result] == ["x", "y", "z"]


def test_empty_candidates_do_not_call_the_reranker() -> None:
    fake = FakeReranker()
    assert rerank("q", [], fake, top_k=3) == []
    assert fake.calls == []


def test_wrong_number_of_scores_is_an_error() -> None:
    class Broken(FakeReranker):
        def score(self, query: str, texts: object) -> list[float]:
            return [1.0]

    with pytest.raises(ValueError, match="scores"):
        rerank("q", [hit("a", "a"), hit("b", "b")], Broken(), top_k=2)


def test_model_is_loaded_pinned_safe_without_telemetry_and_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

    class SpyModel:
        def __init__(self, *args: object, **kwargs: object) -> None:
            calls.append((args, kwargs))

        def predict(self, pairs: list[tuple[str, str]], **_kwargs: object) -> list[float]:
            return [float(len(b)) for _, b in pairs]

    import sentence_transformers

    monkeypatch.setattr(sentence_transformers, "CrossEncoder", SpyModel)
    monkeypatch.delenv("HF_HUB_DISABLE_TELEMETRY", raising=False)

    reranker = CrossEncoderReranker("org/model", "abc123def")
    assert calls == []  # nothing is loaded (or downloaded) on construction
    assert reranker.score("q", ["a", "bbb"]) == [1.0, 3.0]
    reranker.score("q", ["c"])
    assert reranker.score("q", []) == []
    assert len(calls) == 1
    args, kwargs = calls[0]
    assert args == ("org/model",)
    assert kwargs["revision"] == "abc123def"
    assert kwargs["trust_remote_code"] is False
    assert kwargs["model_kwargs"] == {"use_safetensors": True}
    assert os.environ["HF_HUB_DISABLE_TELEMETRY"] == "1"
