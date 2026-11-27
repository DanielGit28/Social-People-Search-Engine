"""OpenSearch index definition: `people_v1` behind the `people` alias (PLAN.md Section 6)."""

from typing import Any

ALIAS = "people"
INDEX_V1 = "people_v1"

SETTINGS: dict[str, Any] = {
    "number_of_shards": 1,
    "number_of_replicas": 0,
    "refresh_interval": "1s",
    "analysis": {
        "filter": {
            "edge_2_15": {"type": "edge_ngram", "min_gram": 2, "max_gram": 15},
            "edge_2_30": {"type": "edge_ngram", "min_gram": 2, "max_gram": 30},
        },
        "normalizer": {
            "folded": {"type": "custom", "filter": ["lowercase", "asciifolding"]},
        },
        "analyzer": {
            # Words, lowercased, accents folded: "José Rodríguez" -> [jose, rodriguez]
            "name_text": {
                "type": "custom",
                "tokenizer": "standard",
                "filter": ["lowercase", "asciifolding"],
            },
            # Index-time prefixes of each word: rodriguez -> ro, rod, rodr, ...
            "name_prefix": {
                "type": "custom",
                "tokenizer": "standard",
                "filter": ["lowercase", "asciifolding", "edge_2_15"],
            },
            # Handles are one token ("maria.rodriguez.kodama"); index its prefixes.
            "handle_prefix": {
                "type": "custom",
                "tokenizer": "keyword",
                "filter": ["lowercase", "edge_2_30"],
            },
            "handle_search": {"type": "custom", "tokenizer": "keyword", "filter": ["lowercase"]},
        },
    },
}


def _text_with_keyword() -> dict[str, Any]:
    return {
        "type": "text",
        "analyzer": "name_text",
        "fields": {"keyword": {"type": "keyword", "normalizer": "folded"}},
    }


MAPPINGS: dict[str, Any] = {
    "dynamic": "strict",
    "properties": {
        "id": {"type": "long"},
        "handle": {
            "type": "keyword",
            "fields": {
                "prefix": {
                    "type": "text",
                    "analyzer": "handle_prefix",
                    "search_analyzer": "handle_search",
                }
            },
        },
        "full_name": {
            "type": "text",
            "analyzer": "name_text",
            "fields": {
                "prefix": {
                    "type": "text",
                    "analyzer": "name_prefix",
                    "search_analyzer": "name_text",
                },
                "keyword": {"type": "keyword", "normalizer": "folded"},
            },
        },
        "headline": {"type": "text", "analyzer": "name_text"},
        "title": _text_with_keyword(),
        "company_id": {"type": "long"},
        "school_id": {"type": "long"},
        "city_id": {"type": "long"},
        "company_name": _text_with_keyword(),
        "school_name": _text_with_keyword(),
        "city_name": _text_with_keyword(),
        "country": {"type": "keyword"},
        "location": {"type": "geo_point"},
        "is_private": {"type": "boolean"},
        "connection_count": {"type": "integer"},
        "version": {"type": "long"},
        # No `popularity` field: it lives in Redis (pop:7d) so the indexer stays the only
        # writer and external versioning stays sound.
    },
}


def index_body() -> dict[str, Any]:
    return {"settings": SETTINGS, "mappings": MAPPINGS}
