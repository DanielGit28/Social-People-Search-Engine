"""OpenSearch index definition: `people_v2` behind the `people` alias (PLAN.md Section 6).

v2 adds the `embedding` vector (S1, hybrid search). Readers and writers only ever use the
alias, so moving to a new index version is a bootstrap (backfill) away.
"""

from typing import Any

ALIAS = "people"
INDEX = "people_v2"
HYBRID_PIPELINE = "people-hybrid"

SETTINGS: dict[str, Any] = {
    "knn": True,  # static setting: only at index creation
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


def _text_with_keyword(english: bool = False) -> dict[str, Any]:
    fields: dict[str, Any] = {"keyword": {"type": "keyword", "normalizer": "folded"}}
    if english:
        # Stemmed + stopwords, for descriptive (hybrid) queries: "managers" ~ "Manager".
        fields["en"] = {"type": "text", "analyzer": "english"}
    return {"type": "text", "analyzer": "name_text", "fields": fields}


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
        "headline": {
            "type": "text",
            "analyzer": "name_text",
            "fields": {"en": {"type": "text", "analyzer": "english"}},
        },
        "title": _text_with_keyword(english=True),
        "company_id": {"type": "long"},
        "school_id": {"type": "long"},
        "city_id": {"type": "long"},
        "company_name": _text_with_keyword(),
        "company_industry": _text_with_keyword(),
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


def embedding_field(dims: int) -> dict[str, Any]:
    """HNSW on the Lucene engine: pure Java (no native library), supports efficient
    filtering (privacy filters inside the k-NN search), and runs on small instances."""
    return {
        "type": "knn_vector",
        "dimension": dims,
        "space_type": "cosinesimil",
        "method": {
            "name": "hnsw",
            "engine": "lucene",
            "parameters": {"m": 16, "ef_construction": 128},
        },
    }


def index_body(embedding_dims: int | None = None) -> dict[str, Any]:
    mappings = {**MAPPINGS, "properties": dict(MAPPINGS["properties"])}
    if embedding_dims:
        mappings["properties"]["embedding"] = embedding_field(embedding_dims)
    return {"settings": SETTINGS, "mappings": mappings}


def hybrid_pipeline(keyword_weight: float, semantic_weight: float) -> dict[str, Any]:
    """Search pipeline for the `hybrid` query: min-max normalize each sub-query's scores
    (BM25 and cosine live on different scales), then a weighted arithmetic mean."""
    return {
        "description": "BM25 + k-NN score normalization for hybrid people search",
        "phase_results_processors": [
            {
                "normalization-processor": {
                    "normalization": {"technique": "min_max"},
                    "combination": {
                        "technique": "arithmetic_mean",
                        "parameters": {"weights": [keyword_weight, semantic_weight]},
                    },
                }
            }
        ],
    }
