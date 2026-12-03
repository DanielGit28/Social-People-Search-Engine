import math

import pytest

from core.ranking import Candidate, Viewer, Weights, rank

V = Viewer(1, company_id=10, school_id=20, city_id=30)
W = Weights()


def c(id: int, text: float = 1.0, **kw) -> Candidate:
    return Candidate(id=id, raw_text_score=text, **kw)


def test_text_only_order_without_social_signals():
    out = rank(Viewer(None), [c(1, 2.0), c(2, 4.0), c(3, 1.0)], W)
    assert [r.candidate.id for r in out] == [2, 1, 3]
    assert out[0].breakdown["text"] == 1.0 and out[0].degree is None and out[0].reasons == []


def test_same_text_different_social_context_changes_order():
    a, b = c(2, is_deg1=True, mutuals=5), c(3, mutuals=5)
    assert [r.candidate.id for r in rank(V, [b, a], W)] == [2, 3]
    # Per the plan's formula, many mutuals can outweigh a direct connection with none.
    assert [r.candidate.id for r in rank(V, [c(2, is_deg1=True), c(3, mutuals=12)], W)] == [3, 2]
    stronger_b = c(3, mutuals=500, company_id=10, school_id=20, city_id=30)
    assert [r.candidate.id for r in rank(V, [a, stronger_b], W)] == [3, 2]


def test_score_formula_matches_plan():
    r = rank(V, [c(2, is_deg1=True, mutuals=12, company_id=10, city_id=30, pop=0.5)], W)[0]
    expected = 1.0 + 3.0 + 0.8 * math.log1p(12) + 0.7 + 0.4 + 0.3 * 0.5
    assert r.score == pytest.approx(expected, abs=1e-3)
    assert r.breakdown["total"] == pytest.approx(expected, abs=1e-3)
    assert r.degree == 1


def test_degree_two_needs_mutuals_and_no_direct_connection():
    assert rank(V, [c(2, mutuals=3)], W)[0].degree == 2
    assert rank(V, [c(2)], W)[0].degree is None
    assert rank(V, [c(2, is_deg1=True, mutuals=3)], W)[0].degree == 1


def test_gate_stops_weak_text_match_winning_on_social_alone():
    exact = c(2, text=10.0)  # strong text match, stranger
    weak_friend = c(3, text=1.0, is_deg1=True, mutuals=17, company_id=10)  # text 0.1 < floor
    out = rank(V, [weak_friend, exact], W)
    assert out[0].candidate.id == 2
    friend = next(r for r in out if r.candidate.id == 3)
    assert friend.breakdown["gate"] == 0.0
    assert friend.score == pytest.approx(0.1)
    # Above the floor, the same friend gets the full social boost.
    out = rank(V, [c(3, text=4.0, is_deg1=True, mutuals=17), c(2, text=10.0)], W)
    assert out[0].candidate.id == 3


def test_gate_disabled_lets_social_dominate():
    out = rank(
        V, [c(3, text=1.0, is_deg1=True, mutuals=17), c(2, text=10.0)], Weights(text_floor=0)
    )
    assert out[0].candidate.id == 3


def test_reasons_are_human_readable_strongest_first_and_capped():
    r = rank(
        V,
        [
            c(
                2,
                is_deg1=True,
                mutuals=12,
                company_id=10,
                company_name="Kodama Labs",
                school_id=20,
                school_name="UCR",
                city_id=30,
                city_name="Heredia",
            )
        ],
        W,
    )[0]
    assert r.reasons == ["1st degree connection", "12 mutual connections", "Also at Kodama Labs"]
    assert rank(V, [c(2, mutuals=1)], W)[0].reasons == ["1 mutual connection"]
    assert rank(V, [c(2, city_id=30, city_name="Heredia")], W)[0].reasons == ["Near you (Heredia)"]


def test_ties_broken_by_id_for_stable_pagination():
    out = rank(V, [c(9), c(4), c(7)], W)
    assert [r.candidate.id for r in out] == [4, 7, 9]


def test_weights_from_mapping_ignores_unknown_and_coerces():
    w = Weights.from_mapping({"deg1": "2.5", "bogus": 1})
    assert w.deg1 == 2.5 and w.deg2 == 1.5


def test_empty_and_zero_scores():
    assert rank(V, [], W) == []
    assert rank(V, [c(2, text=0.0)], W)[0].breakdown["text"] == 0.0


def test_hybrid_mode_gates_social_boosts_to_near_best_matches():
    # A 0.6-text friend-of-company beats a 1.0 stranger in keyword mode (gate 0.3) ...
    friendish = c(2, text=0.6, company_id=10, city_id=30, mutuals=5)
    stranger = c(3, text=1.0)
    assert rank(V, [friendish, stranger], W)[0].candidate.id == 2
    # ... but not in hybrid mode, where the query's constraints should win (gate 0.75).
    out = rank(V, [friendish, stranger], W.for_mode("hybrid"))
    assert out[0].candidate.id == 3 and out[1].breakdown["gate"] == 0.0
    assert W.for_mode("keyword") == W
