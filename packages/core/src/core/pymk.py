"""People You May Know: pure candidate selection and scoring (PLAN.md Section 8).

    score = 1.0*ln(1+mutuals) + 0.6*same_company + 0.4*same_school + 0.3*same_city + 0.1*pop

No I/O here: core.pymk_engine fetches the graph from Redis and profiles from OpenSearch,
then calls these functions. Reasons use the same phrasing as search (core.ranking.explain).
"""

import math
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from core.ranking import Candidate, Ranked, Viewer, explain, same

FRIEND_SAMPLE = 200  # friends whose sets we expand; bounds the cost for hub users
FOF_LIMIT = 1000  # friends-of-friends kept (by mutual count) before profile lookup
COLD_START_LIMIT = 100  # same company/school candidates from OpenSearch
STORED = 50  # top-N kept in pymk:{id}


@dataclass(frozen=True)
class PymkWeights:
    mutuals: float = 1.0
    same_company: float = 0.6
    same_school: float = 0.4
    same_city: float = 0.3
    pop: float = 0.1

    @classmethod
    def from_mapping(cls, overrides: Mapping[str, Any] | None) -> "PymkWeights":
        known = {k: float(v) for k, v in (overrides or {}).items() if k in cls.__dataclass_fields__}
        return cls(**known)


def sample_friends(sizes: Mapping[int, int], cap: int = FRIEND_SAMPLE) -> list[int]:
    """At most `cap` friends, preferring smaller sets: a hub friend adds thousands of weak
    candidates for one mutual each, a small circle adds a few strong ones."""
    return [f for f, _ in sorted(sizes.items(), key=lambda kv: (kv[1], kv[0]))[:cap]]


def count_mutuals(friend_sets: Iterable[Iterable[int]], exclude: set[int]) -> Counter[int]:
    """How many of the user's (sampled) friends each candidate is connected to."""
    counts: Counter[int] = Counter()
    for members in friend_sets:
        counts.update(m for m in members if m not in exclude)
    return counts


def top_by_mutuals(counts: Counter[int], limit: int = FOF_LIMIT) -> list[int]:
    """Highest mutual counts first; ties by id so the cut is deterministic."""
    return [c for c, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]]


def score(viewer: Viewer, candidates: list[Candidate], weights: PymkWeights) -> list[Ranked]:
    """Order suggestions by score (desc), ties by id. `Candidate.mutuals` and `.pop` (already
    normalized to [0, 1]) must be filled in; text score is unused."""
    ranked = [_score(viewer, c, weights) for c in candidates]
    ranked.sort(key=lambda r: (-r.score, r.candidate.id))
    return ranked


def _score(viewer: Viewer, c: Candidate, w: PymkWeights, max_reasons: int = 3) -> Ranked:
    same_company = same(viewer.company_id, c.company_id)
    same_school = same(viewer.school_id, c.school_id)
    same_city = same(viewer.city_id, c.city_id)
    parts = {
        "mutuals": w.mutuals * math.log1p(c.mutuals),
        "same_company": w.same_company * same_company,
        "same_school": w.same_school * same_school,
        "same_city": w.same_city * same_city,
        "pop": w.pop * c.pop,
    }
    total = sum(parts.values())
    breakdown = {k: round(v, 4) for k, v in parts.items() if v}
    breakdown["total"] = round(total, 4)
    return Ranked(
        candidate=c,
        score=round(total, 4),
        degree=2 if c.mutuals > 0 else None,
        reasons=explain(c, parts, False, same_company, same_school, same_city)[:max_reasons],
        breakdown=breakdown,
    )
