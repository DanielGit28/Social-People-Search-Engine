"""Typed settings loaded from environment variables (and `.env` locally)."""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    env: Literal["local", "test", "demo", "prod"] = "local"
    service_name: str = "unknown"
    log_level: str = "INFO"
    # auto = pretty console when env=local, JSON otherwise
    log_format: Literal["auto", "json", "console"] = "auto"
    log_raw_queries: bool = True

    database_url: str = "postgresql+psycopg://people:people@localhost:5432/people"
    redis_url: str = "redis://localhost:6380/0"
    opensearch_url: str = "http://localhost:9200"
    kafka_bootstrap: str = "localhost:29092"

    readiness_timeout_s: float = 2.0

    # Pipeline tuning
    relay_batch_size: int = 500
    relay_poll_interval_s: float = 0.1
    consumer_batch_size: int = 200
    consumer_batch_timeout_s: float = 0.25
    # "wait_for" makes index.applied mean "searchable" (honest freshness), at <=1 s per batch
    index_refresh: str = "wait_for"


@lru_cache
def get_settings() -> Settings:
    return Settings()
