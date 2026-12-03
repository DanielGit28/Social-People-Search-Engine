"""OpenSearch query builders (pure). Privacy is applied INSIDE the query so top-k stays correct.

Retrieval only: social re-ranking happens afterwards in core.ranking.
"""

from typing import Any

TYPEAHEAD_CANDIDATES = 50
SEARCH_CANDIDATES = 200

SOURCE_FIELDS = [
    "id",
    "handle",
    "full_name",
    "headline",
    "title",
    "company_id",
    "company_name",
    "school_id",
    "school_name",
    "city_id",
    "city_name",
    "country",
    "is_private",
    "connection_count",
]


def privacy_filter(
    viewer_id: int | None, connections: list[int], blocked: list[int]
) -> dict[str, Any]:
    """Visible = public OR my 1st-degree; never blocked (either direction); never myself."""
    visible: list[dict[str, Any]] = [{"term": {"is_private": False}}]
    if connections:
        visible.append({"terms": {"id": connections}})
    must_not: list[dict[str, Any]] = []
    if blocked:
        must_not.append({"terms": {"id": blocked}})
    if viewer_id is not None:
        must_not.append({"term": {"id": viewer_id}})
    return {
        "bool": {
            "filter": [{"bool": {"should": visible, "minimum_should_match": 1}}],
            "must_not": must_not,
        }
    }


def typeahead_query(
    q: str, privacy: dict[str, Any], size: int = TYPEAHEAD_CANDIDATES
) -> dict[str, Any]:
    """Prefix + typo tolerant + accent-insensitive name lookup.

    - every typed word must prefix-match (`jose rodri` doesn't return every José)
    - fuzzy matching runs through the analyzer, so accents/case fold before fuzzing
    """
    q = q.strip()
    should: list[dict[str, Any]] = [
        {"match": {"full_name.prefix": {"query": q, "operator": "and", "boost": 3}}},
        {
            "match": {
                "full_name": {
                    "query": q,
                    "operator": "and",
                    "fuzziness": "AUTO",
                    "prefix_length": 1,
                    "boost": 1.5,
                }
            }
        },
        {"match": {"handle.prefix": {"query": q.lower(), "boost": 2}}},
        {"match": {"title": {"query": q, "operator": "and", "boost": 0.5}}},
        {"match": {"company_name": {"query": q, "operator": "and", "boost": 0.5}}},
    ]
    return {
        "size": size,
        "_source": SOURCE_FIELDS,
        "track_total_hits": False,
        "query": {
            "bool": {
                "should": should,
                "minimum_should_match": 1,
                "filter": [privacy],
            }
        },
    }


def search_filters(
    privacy: dict[str, Any],
    company_id: int | None = None,
    school_id: int | None = None,
    city_id: int | None = None,
) -> list[dict[str, Any]]:
    filters: list[dict[str, Any]] = [privacy]
    for field_name, value in (
        ("company_id", company_id),
        ("school_id", school_id),
        ("city_id", city_id),
    ):
        if value is not None:
            filters.append({"term": {field_name: value}})
    return filters


def keyword_query(q: str, filters: list[dict[str, Any]]) -> dict[str, Any]:
    """BM25 over name/headline/title/company/school (+ phrase boosts), or match_all to browse."""
    q = q.strip()
    if not q:
        return {"bool": {"must": [{"match_all": {}}], "filter": filters}}
    must = [
        {
            "multi_match": {
                "query": q,
                "type": "best_fields",
                "fields": [
                    "full_name^3",
                    "full_name.prefix^1",
                    "title^2",
                    "headline",
                    "company_name^1.5",
                    "school_name",
                    "city_name",
                ],
                "operator": "or",
                "minimum_should_match": "2<75%",
                "fuzziness": "AUTO",
                "prefix_length": 1,
            }
        }
    ]
    should = [
        {"match_phrase": {"full_name": {"query": q, "boost": 3}}},
        {"match_phrase": {"title": {"query": q, "boost": 1.5}}},
    ]
    return {"bool": {"must": must, "should": should, "filter": filters}}


def search_query(
    q: str,
    privacy: dict[str, Any],
    company_id: int | None = None,
    school_id: int | None = None,
    city_id: int | None = None,
    size: int = SEARCH_CANDIDATES,
) -> dict[str, Any]:
    """Full search over name/headline/title/company/school with exact-id filters.

    An empty `q` with filters means "browse" (e.g. everyone at a company).
    """
    filters = search_filters(privacy, company_id, school_id, city_id)
    return {
        "size": size,
        "_source": SOURCE_FIELDS,
        "track_total_hits": False,
        "query": keyword_query(q, filters),
    }


# Dropped from descriptive queries: they'd count toward minimum_should_match without meaning.
STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "at",
        "for",
        "from",
        "in",
        "of",
        "on",
        "or",
        "the",
        "to",
        "who",
        "with",
        "de",
        "del",
        "el",
        "en",
        "la",
        "las",
        "los",
        "para",
        "por",
        "que",
        "y",
        "con",
    ]
)
DESCRIPTIVE_FIELDS = [
    "title.en^2",
    "title^2",
    "headline.en",
    "company_name^1.5",
    "company_industry^1.5",
    "city_name^1.5",
    "school_name",
    # Low: names still match ("maria in Kodama"), but a description word must not win through
    # a rare surname ("Heredia" the surname outscored living in Heredia at 200K users).
    "full_name^0.5",
]


def descriptive_terms(q: str) -> list[str]:
    return [t for t in q.lower().split() if t not in STOPWORDS]


DESCRIPTIVE_MIN_MATCH = "3<75%"  # <=3 terms: all; more: 75% (a typo or extra word is fine)


def descriptive_query(q: str, filters: list[dict[str, Any]]) -> dict[str, Any]:
    """Keyword side of hybrid search, for queries that DESCRIBE people ("product managers in
    Bogota"): each meaningful term may match a different field (title vs city), with typo
    tolerance. Up to 3 terms must ALL match (at 200K users, "2 of 3" let "backend engineer"
    without "Heredia" flood the top); longer queries need 75%. Plain `best_fields` needs most
    terms inside ONE field, so it finds nobody for such queries. (`cross_fields` would, but
    drops fuzziness.)"""
    terms = descriptive_terms(q)
    if not terms:
        return keyword_query(q, filters)
    per_term = [
        {
            "multi_match": {
                "query": term,
                "type": "best_fields",
                "fields": DESCRIPTIVE_FIELDS,
                "fuzziness": "AUTO",
                "prefix_length": 1,
            }
        }
        for term in terms
    ]
    return {
        "bool": {
            "should": per_term,
            "minimum_should_match": DESCRIPTIVE_MIN_MATCH,
            "filter": filters,
        }
    }


def hybrid_query(
    q: str,
    vector: list[float],
    privacy: dict[str, Any],
    company_id: int | None = None,
    school_id: int | None = None,
    city_id: int | None = None,
    size: int = SEARCH_CANDIDATES,
) -> dict[str, Any]:
    """S1: BM25 + k-NN on the profile embedding, fused by the `people-hybrid` search pipeline
    (min-max normalization, weighted mean). The SAME filters go into both sub-queries:
    privacy is enforced inside the k-NN search too (efficient filtering), so top-k stays
    correct and a private/blocked profile can't come back through the semantic side."""
    filters = search_filters(privacy, company_id, school_id, city_id)
    semantic = {
        "knn": {"embedding": {"vector": vector, "k": size, "filter": {"bool": {"filter": filters}}}}
    }
    return {
        "size": size,
        "_source": SOURCE_FIELDS,
        "query": {"hybrid": {"queries": [descriptive_query(q, filters), semantic]}},
    }


# --- PYMK -----------------------------------------------------------------------------


def suggestion_filter(user_id: int, exclude: set[int]) -> dict[str, Any]:
    """Who may be SUGGESTED: public profiles only (a suggestion is never a 1st-degree
    connection, and private profiles are visible only to those), minus `exclude`
    (self, existing connections, blocks in either direction)."""
    return {
        "bool": {
            "filter": [{"term": {"is_private": False}}],
            "must_not": [{"terms": {"id": sorted(exclude | {user_id})}}],
        }
    }


def docs_by_ids_query(ids: list[int], allowed: dict[str, Any]) -> dict[str, Any]:
    """Profiles for known ids, still subject to `allowed` (privacy can change after scoring)."""
    return {
        "size": len(ids),
        "_source": SOURCE_FIELDS,
        "track_total_hits": False,
        "query": {"bool": {"filter": [{"terms": {"id": ids}}, allowed]}},
    }


def cold_start_query(
    allowed: dict[str, Any],
    company_id: int | None,
    school_id: int | None,
    size: int,
) -> dict[str, Any] | None:
    """Same company and/or school, for users with few or no connections. Constant scores
    mirror the PYMK weights so people sharing both come first; ties by id (deterministic)."""
    should: list[dict[str, Any]] = []
    if company_id is not None:
        should.append(
            {"constant_score": {"filter": {"term": {"company_id": company_id}}, "boost": 0.6}}
        )
    if school_id is not None:
        should.append(
            {"constant_score": {"filter": {"term": {"school_id": school_id}}, "boost": 0.4}}
        )
    if not should:
        return None
    return {
        "size": size,
        "_source": SOURCE_FIELDS,
        "track_total_hits": False,
        "sort": ["_score", {"id": "asc"}],
        "query": {"bool": {"should": should, "minimum_should_match": 1, "filter": [allowed]}},
    }
