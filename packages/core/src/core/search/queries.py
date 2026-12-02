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
    filters: list[dict[str, Any]] = [privacy]
    for field_name, value in (
        ("company_id", company_id),
        ("school_id", school_id),
        ("city_id", city_id),
    ):
        if value is not None:
            filters.append({"term": {field_name: value}})

    q = q.strip()
    must: list[dict[str, Any]]
    should: list[dict[str, Any]] = []
    if q:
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
    else:
        must = [{"match_all": {}}]
    return {
        "size": size,
        "_source": SOURCE_FIELDS,
        "track_total_hits": False,
        "query": {"bool": {"must": must, "should": should, "filter": filters}},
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
