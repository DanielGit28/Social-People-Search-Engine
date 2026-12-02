"""OpenSearch hits -> ranking candidates -> API items. Shared by search and PYMK."""

from collections import Counter
from typing import Any

from core.ranking import Candidate, Ranked


def to_candidates(hits: list[dict[str, Any]]) -> list[Candidate]:
    out = []
    for h in hits:
        s = h["_source"]
        out.append(
            Candidate(
                id=int(s["id"]),
                raw_text_score=float(h.get("_score") or 0.0),
                company_id=s.get("company_id"),
                school_id=s.get("school_id"),
                city_id=s.get("city_id"),
                company_name=s.get("company_name"),
                school_name=s.get("school_name"),
                city_name=s.get("city_name"),
                source=s,
            )
        )
    return out


def to_item(r: Ranked) -> dict[str, Any]:
    s = r.candidate.source
    return {
        "id": r.candidate.id,
        "handle": s.get("handle"),
        "full_name": s.get("full_name"),
        "headline": s.get("headline"),
        "title": s.get("title"),
        "company": s.get("company_name"),
        "company_id": s.get("company_id"),
        "school": s.get("school_name"),
        "school_id": s.get("school_id"),
        "city": s.get("city_name"),
        "city_id": s.get("city_id"),
        "is_private": s.get("is_private", False),
        "degree": r.degree,
        "mutual_count": r.candidate.mutuals,
        "reasons": r.reasons,
        "score": r.score,
        "score_breakdown": r.breakdown,
    }


FACET_DIMENSIONS = (("company", "company_id"), ("school", "school_id"), ("city", "city_id"))


def facets(items: list[dict[str, Any]], per_dimension: int = 8) -> dict[str, list[dict[str, Any]]]:
    """Counts per company/school/city over the whole ranked list (not just the page), for the
    filter sidebar. Most common first, ties by name."""
    out: dict[str, list[dict[str, Any]]] = {}
    for name_field, id_field in FACET_DIMENSIONS:
        counts: Counter[tuple[int, str]] = Counter(
            (item[id_field], item[name_field])
            for item in items
            if item.get(id_field) is not None and item.get(name_field)
        )
        top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0][1]))[:per_dimension]
        out[name_field] = [{"id": i, "name": n, "count": c} for (i, n), c in top]
    return out
