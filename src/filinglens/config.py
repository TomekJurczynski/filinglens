"""Application settings. The only module that reads environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, Self

from pydantic import Field, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

MAX_SEC_RPS = 10  # SEC limit is 10 requests per second

# Price table (USD per 1M tokens: input, output). Cost is computed from the token counts of the
# response and THIS table, never from LiteLLM's own price list (it lags behind new models and
# silently returns 0 for unknown ones). Keys are LiteLLM model names. Check the numbers against
# the provider consoles before a full evaluation run; last checked: see docs/eval-history.md.
MODEL_PRICES_USD_PER_MTOK: dict[str, tuple[float, float]] = {
    "groq/openai/gpt-oss-120b": (0.33, 0.71),  # console.groq.com/docs/models
    "groq/openai/gpt-oss-20b": (0.17, 0.36),
    "anthropic/claude-sonnet-5-5": (2.00, 10.00),
    "anthropic/claude-haiku-5-5": (0.10, 0.50),  # up to 100K prompt tokens
}


class UnknownModelPriceError(KeyError):
    """A model that is not in MODEL_PRICES_USD_PER_MTOK was called: add its price first."""


def cost_usd(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    """Cost of one call from token counts. Unknown models fail loudly instead of costing 0."""
    try:
        price_in, price_out = MODEL_PRICES_USD_PER_MTOK[model]
    except KeyError:
        raise UnknownModelPriceError(
            f"No price for {model!r} in config.MODEL_PRICES_USD_PER_MTOK"
        ) from None
    return (prompt_tokens * price_in + completion_tokens * price_out) / 1_000_000


_RATE_PERIODS = {"second": 1, "minute": 60, "hour": 3600}


def parse_rate(text: str) -> tuple[int, int] | None:
    """ "20/minute" -> (20, 60). Empty text means no limit."""
    if not text.strip():
        return None
    count, _, period = (part.strip() for part in text.partition("/"))
    if not count.isdigit() or int(count) < 1 or period not in _RATE_PERIODS:
        raise ValueError(
            f"RATE_LIMIT '{text}' must look like 20/minute (second, minute or hour) or be empty"
        )
    return int(count), _RATE_PERIODS[period]


class ConfigError(Exception):
    """Raised at startup when the configuration is invalid; the message is meant for humans."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", case_sensitive=False
    )

    # Profile
    app_env: Literal["local", "test", "prod"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    # LLM (LiteLLM names: <provider>/<model>)
    llm_model: str = ""
    llm_fallback_model: str = ""
    judge_model: str = ""
    llm_temperature: float = Field(0.0, ge=0.0, le=2.0)
    llm_seed: int | None = None  # sent to the generator when set (reduces run-to-run variance?)
    llm_reasoning_effort: Literal["", "low", "medium", "high"] = ""  # gpt-oss only; "" = default
    llm_max_output_tokens: int = Field(2048, gt=0)  # bounds the worst-case cost of one call
    llm_timeout_s: int = Field(60, gt=0)
    llm_max_retries: int = Field(3, ge=0)
    groq_api_key: str = ""
    anthropic_api_key: str = ""

    # Embeddings and reranker
    embed_model: str = "BAAI/bge-small-en-v1.5"
    # Commit hash of the model repository: the download is pinned, never "latest".
    embed_model_revision: str = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
    rerank_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    rerank_model_revision: str = "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    hf_home: str = ""
    embed_batch_size: int = Field(128, gt=0)

    # RAG
    chunk_size: int = Field(900, gt=0)
    chunk_overlap: int = Field(120, ge=0)
    retrieval_mode: Literal["vector", "hybrid", "hybrid_rerank"] = "hybrid_rerank"
    top_k_vector: int = Field(20, gt=0)
    top_k_bm25: int = Field(20, gt=0)
    rerank_candidates: int = Field(15, gt=0)
    top_k_final: int = Field(8, gt=0)  # v1.1.0; rung 1 (v1.0.0) used 6
    rrf_k: int = Field(60, gt=0)
    # Weight of the RRF rank in the reranker order; 0 = off. v1.1.0: 0.3, rung 1 (v1.0.0): 0.
    rerank_blend: float = Field(0.3, ge=0.0, le=1.0)
    # Cosine of the best vector hit; below it the answer is insufficient_evidence without an LLM.
    # It applies to the best VECTOR hit only: a chunk found only by BM25 cannot rescue an answer.
    # Calibrated in stage 3 (bge-small gives about 0.63 even for unrelated questions).
    # Calibration (stage 3, retrieval signals only, scripts/calibrate_relevance.py), best vector
    # cosine per question:
    #   answerable (n=26)     0.707-0.820
    #   unanswerable (n=7)    0.706-0.800   (on-topic, the fact is simply not in the filings)
    #   off-topic (n=6)       0.475-0.563
    # 0.63 sits in the gap between off-topic and on-topic. It cannot separate unanswerable
    # on-topic questions from answerable ones: refusing those is the job of the prompt and the
    # LLM (refusal accuracy), not of this threshold. Re-check when the full 100-question set runs.
    # Re-measured on 2026-12-07 with 12 stricter off-topic questions (docs/eval-history.md): highest
    # off-topic 0.600, lowest answerable 0.663, lowest on-topic unanswerable 0.684. The margin is
    # about 0.03 on both sides; a question that names a company brings off-topic text close to it.
    min_relevance_score: float = Field(0.63, ge=0.0, le=1.0)

    # Stores: the three paths below are under DATA_DIR unless they are set themselves
    data_dir: Path = Path("./data")
    chroma_dir: Path = Path("./data/index/chroma")
    facts_db: Path = Path("./data/index/facts.sqlite")
    edgar_cache_dir: Path = Path("./data/cache/edgar")
    index_schema_version: int = Field(1, ge=1)

    # SEC EDGAR
    sec_user_agent: str
    sec_max_rps: int = Field(8, gt=0)

    # Agent
    max_agent_steps: int = Field(12, gt=0)
    max_cost_usd: float = Field(0.20, gt=0)
    min_evidence_per_area: int = Field(2, gt=0)
    request_timeout_s: int = Field(120, gt=0)

    # API
    api_host: str = "127.0.0.1"
    api_port: int = Field(8000, gt=0, lt=65536)
    api_key: str = ""  # empty = no authorization (local only)
    rate_limit: str = "20/minute"
    max_upload_mb: int = Field(50, gt=0)
    max_pdf_pages: int = Field(500, gt=0)
    cors_origins: str = "http://localhost:8501"

    # UI
    api_base_url: str = "http://127.0.0.1:8000"

    # Tracing: a local JSONL trace per request (no external service); Langfuse is an optional
    # second exporter. Prompts and texts are recorded only with TRACE_DEBUG.
    trace_enabled: bool = True
    trace_dir: Path | None = None  # default: <DATA_DIR>/traces
    trace_debug: bool = False

    # Langfuse (optional exporter, off by default)
    langfuse_enabled: bool = False
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_host: str = "https://cloud.langfuse.com"

    @model_validator(mode="before")
    @classmethod
    def _comment_only_values_are_unset(cls, data: Any) -> Any:
        """`docker compose` and `docker run --env-file` read "KEY=   # note" as the value
        "# note" (python-dotenv reads ""), which would switch API_KEY on with a public value."""
        if not isinstance(data, dict):
            return data
        return {
            name: value
            for name, value in data.items()
            if not (isinstance(value, str) and value.lstrip().startswith("#"))
        }

    @field_validator("sec_user_agent")
    @classmethod
    def _user_agent_has_contact(cls, value: str) -> str:
        if "@" not in value or not value.isascii():
            raise ValueError(
                "SEC_USER_AGENT must contain an e-mail address and use ASCII characters only, "
                "for example 'Name Surname name@example.com'"
            )
        return value.strip()

    @model_validator(mode="after")
    def _storage_follows_data_dir(self) -> Self:
        derived = {
            "chroma_dir": self.data_dir / "index" / "chroma",
            "facts_db": self.data_dir / "index" / "facts.sqlite",
            "edgar_cache_dir": self.data_dir / "cache" / "edgar",
        }
        for name, path in derived.items():
            if name not in self.model_fields_set:
                object.__setattr__(self, name, path)
        return self

    @model_validator(mode="after")
    def _cross_field_rules(self) -> Self:
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError(
                f"CHUNK_OVERLAP ({self.chunk_overlap}) must be smaller than "
                f"CHUNK_SIZE ({self.chunk_size})"
            )
        if self.sec_max_rps > MAX_SEC_RPS:
            raise ValueError(f"SEC_MAX_RPS ({self.sec_max_rps}) must not exceed {MAX_SEC_RPS}")
        parse_rate(self.rate_limit)
        if self.app_env == "prod" and not self.api_key:
            raise ValueError("API_KEY is required when APP_ENV=prod")
        if self.langfuse_enabled and not (self.langfuse_public_key and self.langfuse_secret_key):
            raise ValueError(
                "LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY are required to enable it"
            )
        return self


def _describe(error: ValidationError) -> str:
    lines = ["Invalid configuration:"]
    for item in error.errors():
        name = ".".join(str(part) for part in item["loc"]).upper()
        if item["type"] == "missing":
            lines.append(f"  - {name} is not set. Add it to .env (see .env.example).")
        else:
            lines.append(f"  - {name or 'settings'}: {item['msg'].removeprefix('Value error, ')}")
    return "\n".join(lines)


def load_settings(env_file: str | Path | None = ".env") -> Settings:
    """Build Settings or raise ConfigError with a readable message."""
    try:
        return Settings(_env_file=env_file)  # type: ignore[call-arg]
    except ValidationError as error:
        raise ConfigError(_describe(error)) from None


@lru_cache
def get_settings() -> Settings:
    return load_settings()
