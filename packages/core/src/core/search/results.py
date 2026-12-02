"""OpenSearch hits -> ranking candidates -> API items. Shared by search and PYMK."""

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
        "school": s.get("school_name"),
        "city": s.get("city_name"),
        "is_private": s.get("is_private", False),
        "degree": r.degree,
        "mutual_count": r.candidate.mutuals,
        "reasons": r.reasons,
        "score": r.score,
        "score_breakdown": r.breakdown,
    }
