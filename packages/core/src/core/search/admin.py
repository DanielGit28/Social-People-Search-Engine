"""Index lifecycle (sync client): create `people_v1` behind the `people` alias."""

from typing import Any

from opensearchpy import OpenSearch

from core.logs import get_logger
from core.search.index import ALIAS, INDEX_V1, index_body

log = get_logger(__name__)


def ensure_index(client: OpenSearch, recreate: bool = False) -> str:
    """Idempotent. With `recreate`, drop whatever the alias points to and start fresh."""
    if recreate:
        if client.indices.exists_alias(name=ALIAS):
            for index in client.indices.get_alias(name=ALIAS):
                client.indices.delete(index=index)
                log.info("index.deleted", index=index)
        if client.indices.exists(index=INDEX_V1):
            client.indices.delete(index=INDEX_V1)
    if not client.indices.exists(index=INDEX_V1):
        body: dict[str, Any] = {**index_body(), "aliases": {ALIAS: {"is_write_index": True}}}
        client.indices.create(index=INDEX_V1, body=body)
        log.info("index.created", index=INDEX_V1, alias=ALIAS)
    return INDEX_V1


def set_refresh_interval(client: OpenSearch, interval: str) -> None:
    client.indices.put_settings(index=ALIAS, body={"index": {"refresh_interval": interval}})
