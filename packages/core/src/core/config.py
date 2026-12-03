"""Typed settings loaded from environment variables (and `.env` locally)."""

from functools import lru_cache
from typing import Any, Literal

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

    # Search / ranking. RANKING_WEIGHTS is JSON, e.g. '{"deg1": 2.5, "text_floor": 0.4}'
    ranking_weights: dict[str, Any] = {}
    # PYMK_WEIGHTS is JSON too, e.g. '{"mutuals": 1.2, "same_school": 0.5}'
    pymk_weights: dict[str, Any] = {}
    typeahead_cache_ttl_s: int = 30
    search_cache_ttl_s: int = 60
    # S1 hybrid search. Embeddings are computed at index time (indexer + bootstrap) and for
    # the query in the API; weights are [keyword, semantic] for score normalization.
    embeddings_enabled: bool = True
    embedding_model: str = "minishlab/potion-multilingual-128M"
    # Keyword-leaning: min_max stretches tiny cosine gaps to [0,1], so at 0.5/0.5 a pure vector
    # look-alike in another city tied a profile matching every word. Semantic still supplies all
    # results when the words match nothing.
    hybrid_weights: tuple[float, float] = (0.7, 0.3)
    hybrid_candidates: int = 200
    # signals-worker: how often pop:7d is rebuilt from the daily click ZSETs
    pop_rebuild_interval_s: float = 60.0
    # Fixed-window rate limit per client IP; 0 disables (load tests).
    rate_limit_per_min: int = 600
    # Behind CloudFront: take the client IP from CloudFront-Viewer-Address / X-Forwarded-For.
    trust_proxy_headers: bool = False


@lru_cache
def get_settings() -> Settings:
    return Settings()
