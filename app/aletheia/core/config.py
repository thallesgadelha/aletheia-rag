"""Application settings, loaded from environment variables prefixed with ``ALETHEIA_``."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ALETHEIA_",
        env_file=".env",
        extra="ignore",
    )

    env: Literal["local", "test", "staging", "production"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # Connection URLs carry credentials, so they are SecretStr: they never show up
    # in reprs, logs or error messages by accident.
    database_url: SecretStr = SecretStr(
        "postgresql+asyncpg://aletheia:aletheia@localhost:5432/aletheia"
    )
    redis_url: SecretStr = SecretStr("redis://localhost:6379/0")
    rabbitmq_url: SecretStr = SecretStr("amqp://aletheia:aletheia@localhost:5672/")

    readiness_timeout_seconds: float = Field(default=2.0, gt=0, le=30)

    # Ingestion
    storage_dir: Path = Path("data/blobs")
    max_upload_bytes: int = Field(default=20 * 1024 * 1024, gt=0)
    ingest_queue: str = Field(default="aletheia.ingest", pattern=r"^[\w.-]+$")
    worker_metrics_port: int = Field(default=9100, ge=1, le=65535)
    worker_prefetch: int = Field(default=4, ge=1, le=64)
    parse_timeout_seconds: float = Field(default=60.0, gt=0)
    chunk_max_tokens: int = Field(default=256, ge=8)
    chunk_overlap_tokens: int = Field(default=32, ge=0)

    # Retrieval (models are local ONNX files, downloaded once into model_cache_dir)
    model_cache_dir: Path = Path("data/models")
    embedding_models: list[str] = Field(default_factory=lambda: ["bge-small-en-v1.5"])
    default_embedding_model: str = "bge-small-en-v1.5"
    reranker_model: str | None = "Xenova/ms-marco-MiniLM-L-6-v2"

    # Answer generation
    # "extractive" (default) needs nothing and costs nothing; "ollama" runs a local model;
    # "anthropic" calls Claude (needs credentials, billed per token).
    llm_provider: Literal["extractive", "ollama", "anthropic"] = "extractive"
    llm_model: str = "claude-opus-5-5"
    llm_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    llm_max_tokens: int = Field(default=8000, ge=256)
    # Optional: the SDK also reads ANTHROPIC_API_KEY or an `ant auth login` profile.
    anthropic_api_key: SecretStr | None = None
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:3b"
    ollama_num_ctx: int = Field(default=8192, ge=2048)
    ollama_timeout_seconds: float = Field(default=180.0, gt=0)
    answer_top_k: int = Field(default=8, ge=1, le=20)  # evidence chunks sent to the model

    @property
    def dev_auth_enabled(self) -> bool:
        """Header-based identity, for local development and tests only (see SECURITY.md)."""
        return self.env in ("local", "test")


@lru_cache
def get_settings() -> Settings:
    return Settings()
