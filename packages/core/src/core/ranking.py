"""Social re-ranking: a pure function, features in -> scores + reasons out (PLAN.md Section 7).

    social = 3.0*deg1 + 1.5*deg2 + 0.8*ln(1+mutuals)
           + 0.7*same_company + 0.5*same_school + 0.4*same_city + 0.3*pop
    gate   = 1 if text >= text_floor else 0
    score  = 1.0*text + gate * social

The gate: social signals only boost candidates that match the query reasonably well (text
relative to the best match >= text_floor). A weak match (a friend "Mario" for `maria`) can't
outrank a strong match on social signals alone. A hard cut is deliberate: a proportional
gate still let a 0.1-text friend beat an exact-match stranger, and it's easier to explain.
"""

import math
from dataclasses import dataclass, field, replace
from typing import Any


@dataclass(frozen=True)
class Weights:
    text: float = 1.0
    deg1: float = 3.0
    deg2: float = 1.5
    mutuals: float = 0.8
    same_company: float = 0.7
    same_school: float = 0.5
    same_city: float = 0.4
    pop: float = 0.3
    text_floor: float = 0.3
    # Hybrid (S1) scores are min-max fused and compressed near the top, and descriptive
    # queries carry constraints ("in Heredia"): social signals only boost near-best matches.
    hybrid_text_floor: float = 0.75

    def for_mode(self, mode: str) -> "Weights":
        return replace(self, text_floor=self.hybrid_text_floor) if mode == "hybrid" else self

    @classmethod
    def from_mapping(cls, overrides: dict[str, Any] | None) -> "Weights":
        known = {k: float(v) for k, v in (overrides or {}).items() if k in cls.__dataclass_fields__}
        return cls(**known)


@dataclass(frozen=True)
class Viewer:
    id: int | None
    company_id: int | None = None
    school_id: int | None = None
    city_id: int | None = None


@dataclass(frozen=True)
class Candidate:
    id: int
    raw_text_score: float
    company_id: int | None = None
    school_id: int | None = None
    city_id: int | None = None
    company_name: str | None = None
    school_name: str | None = None
    city_name: str | None = None
    is_deg1: bool = False
    mutuals: int = 0
    pop: float = 0.0  # already normalized to [0, 1]
    source: dict[str, Any] = field(default_factory=dict, compare=False)


@dataclass(frozen=True)
class Ranked:
    candidate: Candidate
    score: float
    degree: int | None  # 1, 2, or None (3rd+ / unknown)
    reasons: list[str]
    breakdown: dict[str, float]


def same(a: int | None, b: int | None) -> bool:
    return a is not None and a == b


def normalize_pop(raw: list[float]) -> list[float]:
    """Click popularity -> [0, 1]: log-scaled, divided by the max within the candidate set."""
    top = max(raw, default=0.0)
    if top <= 0:
        return [0.0] * len(raw)
    return [math.log1p(max(p, 0.0)) / math.log1p(top) for p in raw]


def rank(
    viewer: Viewer, candidates: list[Candidate], weights: Weights, max_reasons: int = 3
) -> list[Ranked]:
    """Order candidates by score (desc), ties broken by id for stable pagination."""
    top_text = max((c.raw_text_score for c in candidates), default=0.0)
    ranked = [_score(viewer, c, top_text, weights, max_reasons) for c in candidates]
    ranked.sort(key=lambda r: (-r.score, r.candidate.id))
    return ranked


def _score(viewer: Viewer, c: Candidate, top_text: float, w: Weights, max_reasons: int) -> Ranked:
    text = c.raw_text_score / top_text if top_text > 0 else 0.0
    deg1 = c.is_deg1
    deg2 = not deg1 and c.mutuals > 0
    same_company = same(viewer.company_id, c.company_id)
    same_school = same(viewer.school_id, c.school_id)
    same_city = same(viewer.city_id, c.city_id)

    parts = {
        "deg1": w.deg1 * deg1,
        "deg2": w.deg2 * deg2,
        "mutuals": w.mutuals * math.log1p(c.mutuals),
        "same_company": w.same_company * same_company,
        "same_school": w.same_school * same_school,
        "same_city": w.same_city * same_city,
        "pop": w.pop * c.pop,
    }
    gate = 1.0 if w.text_floor <= 0 or text >= w.text_floor else 0.0
    social = sum(parts.values())
    score = w.text * text + gate * social
    breakdown = {"text": round(w.text * text, 4), "gate": round(gate, 4)}
    breakdown |= {k: round(gate * v, 4) for k, v in parts.items() if v}
    breakdown["total"] = round(score, 4)

    return Ranked(
        candidate=c,
        score=round(score, 4),
        degree=1 if deg1 else (2 if deg2 else None),
        reasons=explain(c, parts, deg1, same_company, same_school, same_city)[:max_reasons],
        breakdown=breakdown,
    )


def explain(
    c: Candidate,
    parts: dict[str, float],
    deg1: bool,
    same_company: bool,
    same_school: bool,
    same_city: bool,
) -> list[str]:
    """Human-readable reasons, strongest contribution first. Shared with PYMK (core.pymk);
    `parts` may omit features a scorer doesn't use."""
    options: list[tuple[float, str]] = []
    if deg1:
        options.append((parts.get("deg1", 0.0), "1st degree connection"))
    if c.mutuals:
        noun = "connection" if c.mutuals == 1 else "connections"
        weight = parts.get("mutuals", 0.0) + parts.get("deg2", 0.0)
        options.append((weight, f"{c.mutuals} mutual {noun}"))
    if same_company and c.company_name:
        options.append((parts.get("same_company", 0.0), f"Also at {c.company_name}"))
    if same_school and c.school_name:
        options.append((parts.get("same_school", 0.0), f"Studied at {c.school_name}"))
    if same_city and c.city_name:
        options.append((parts.get("same_city", 0.0), f"Near you ({c.city_name})"))
    options.sort(key=lambda o: -o[0])
    return [text for _, text in options]
