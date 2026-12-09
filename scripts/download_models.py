"""Download the embedding model and the reranker at the pinned revisions into HF_HOME.

Used when the Docker image is built, so that a container starts without any download. The names
and revisions are the defaults of config.py (no .env is read at build time).
"""

from sentence_transformers import CrossEncoder, SentenceTransformer

from filinglens.config import Settings


def main() -> None:
    defaults = Settings.model_construct()
    SentenceTransformer(defaults.embed_model, revision=defaults.embed_model_revision)
    CrossEncoder(defaults.rerank_model, revision=defaults.rerank_model_revision)


if __name__ == "__main__":
    main()
