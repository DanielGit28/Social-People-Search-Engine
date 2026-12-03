"""Index lifecycle (sync client): the current index version behind the `people` alias, plus the
hybrid search pipeline."""

from typing import Any

from opensearchpy import OpenSearch

from core.logs import get_logger
from core.search.index import ALIAS, HYBRID_PIPELINE, INDEX, hybrid_pipeline, index_body

log = get_logger(__name__)


def ensure_index(
    client: OpenSearch, recreate: bool = False, embedding_dims: int | None = None
) -> str:
    """Idempotent; returns the index the alias points to.

    - `recreate`: drop whatever the alias points to and create the current version (backfill).
    - Otherwise an existing alias is left alone, even if it points to an older version: a
      second index under the same alias would duplicate every search hit. Moving to a new
      version is an explicit `seed bootstrap-index`.
    """
    if recreate:
        if client.indices.exists_alias(name=ALIAS):
            for index in client.indices.get_alias(name=ALIAS):
                client.indices.delete(index=index)
                log.info("index.deleted", index=index)
        if client.indices.exists(index=INDEX):
            client.indices.delete(index=INDEX)
    if client.indices.exists_alias(name=ALIAS):
        current = sorted(client.indices.get_alias(name=ALIAS))
        if INDEX not in current:
            log.warning(
                "index.outdated", alias=ALIAS, points_to=current, expected=INDEX,
                hint="run `make seed` (or `python -m seed bootstrap-index`) to rebuild",
            )  # fmt: skip
        return current[0]
    body: dict[str, Any] = {
        **index_body(embedding_dims),
        "aliases": {ALIAS: {"is_write_index": True}},
    }
    client.indices.create(index=INDEX, body=body)
    log.info("index.created", index=INDEX, alias=ALIAS, embedding_dims=embedding_dims)
    return INDEX


def ensure_hybrid_pipeline(
    client: OpenSearch, keyword_weight: float, semantic_weight: float
) -> None:
    """Idempotent PUT of the score-normalization pipeline used by `mode=hybrid`."""
    client.transport.perform_request(
        "PUT",
        f"/_search/pipeline/{HYBRID_PIPELINE}",
        body=hybrid_pipeline(keyword_weight, semantic_weight),
    )
    log.info(
        "search_pipeline.ready", pipeline=HYBRID_PIPELINE, weights=[keyword_weight, semantic_weight]
    )


def set_refresh_interval(client: OpenSearch, interval: str) -> None:
    client.indices.put_settings(index=ALIAS, body={"index": {"refresh_interval": interval}})
