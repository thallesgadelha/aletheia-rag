"""Application settings, loaded from environment variables prefixed with ``ALETHEIA_``."""

from functools import lru_cache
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


@lru_cache
def get_settings() -> Settings:
    return Settings()
