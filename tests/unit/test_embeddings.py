import os

import pytest

from filinglens.ingestion.embeddings import SentenceTransformerEmbedder


def test_model_is_loaded_pinned_safe_and_without_telemetry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

    class SpyModel:
        def __init__(self, *args: object, **kwargs: object) -> None:
            calls.append((args, kwargs))

        def encode(self, texts: list[str], **_kwargs: object) -> list[list[float]]:
            return [[1.0, 0.0] for _ in texts]

    import sentence_transformers

    monkeypatch.setattr(sentence_transformers, "SentenceTransformer", SpyModel)
    monkeypatch.delenv("HF_HUB_DISABLE_TELEMETRY", raising=False)

    embedder = SentenceTransformerEmbedder("org/model", "abc123def", batch_size=4)
    assert calls == []  # nothing is loaded (or downloaded) on construction
    assert embedder.embed(["a", "b"]) == [[1.0, 0.0], [1.0, 0.0]]
    embedder.embed(["c"])
    assert len(calls) == 1  # loaded once
    args, kwargs = calls[0]
    assert args == ("org/model",)
    assert kwargs["revision"] == "abc123def"
    assert kwargs["trust_remote_code"] is False
    assert kwargs["model_kwargs"] == {"use_safetensors": True}
    assert os.environ["HF_HUB_DISABLE_TELEMETRY"] == "1"
