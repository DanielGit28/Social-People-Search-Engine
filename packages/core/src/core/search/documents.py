"""Postgres row -> search document. Shared by the streaming indexer and the bootstrap job."""

from typing import Any

# Inline on purpose (see decisions log): the same SELECT serves two WHERE variants.
USER_DOC_SELECT = """
SELECT u.id, u.handle, u.full_name, u.headline, u.title,
       u.company_id, co.name AS company_name, co.industry AS company_industry,
       u.school_id, s.name AS school_name,
       u.city_id, ci.name AS city_name, ci.country, ci.lat, ci.lon,
       u.is_private, u.connection_count, u.version
FROM users u
LEFT JOIN companies co ON co.id = u.company_id
LEFT JOIN schools s ON s.id = u.school_id
LEFT JOIN cities ci ON ci.id = u.city_id
"""
USER_DOCS_BY_IDS = USER_DOC_SELECT + "WHERE u.id = ANY(%(ids)s)"
USER_DOCS_ALL = USER_DOC_SELECT + "ORDER BY u.id"


def to_doc(row: dict[str, Any]) -> dict[str, Any]:
    location = (
        {"lat": row["lat"], "lon": row["lon"]}
        if row.get("lat") is not None and row.get("lon") is not None
        else None
    )
    doc = {
        "id": row["id"],
        "handle": row["handle"],
        "full_name": row["full_name"],
        "headline": row["headline"],
        "title": row["title"],
        "company_id": row["company_id"],
        "company_name": row["company_name"],
        "company_industry": row.get("company_industry"),
        "school_id": row["school_id"],
        "school_name": row["school_name"],
        "city_id": row["city_id"],
        "city_name": row["city_name"],
        "country": row["country"],
        "location": location,
        "is_private": row["is_private"],
        "connection_count": row["connection_count"],
        "version": row["version"],
    }
    return {k: v for k, v in doc.items() if v is not None}


def bulk_index_action(index: str, doc: dict[str, Any]) -> dict[str, Any]:
    """Bulk action using external versioning: older or replayed versions are rejected (409)."""
    return {
        "_op_type": "index",
        "_index": index,
        "_id": str(doc["id"]),
        "version": doc["version"],
        "version_type": "external",
        "_source": doc,
    }
