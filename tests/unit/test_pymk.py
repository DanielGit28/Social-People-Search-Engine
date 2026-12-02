import math
from collections import Counter

from core import pymk
from core.pymk import PymkWeights
from core.ranking import Candidate, Viewer, normalize_pop
from core.search import queries

V = Viewer(1, company_id=10, school_id=20, city_id=30)


def c(id: int, mutuals: int = 0, **kw) -> Candidate:
    return Candidate(id=id, raw_text_score=0.0, mutuals=mutuals, **kw)


# --- candidate selection --------------------------------------------------------------


def test_sample_prefers_small_friend_sets_and_is_capped():
    sizes = {7: 1500, 3: 12, 9: 12, 5: 40}
    assert pymk.sample_friends(sizes, cap=3) == [3, 9, 5]  # hub 7 dropped; ties by id


def test_count_mutuals_skips_excluded_users():
    counts = pymk.count_mutuals([[1, 2, 3, 4], [3, 4, 5], [4]], exclude={1, 2})
    assert counts == Counter({4: 3, 3: 2, 5: 1})


def test_top_by_mutuals_orders_by_count_then_id():
    assert pymk.top_by_mutuals(Counter({9: 2, 4: 2, 7: 5, 1: 1}), limit=3) == [7, 4, 9]


# --- scoring --------------------------------------------------------------------------


def test_mutuals_and_shared_context_order_suggestions():
    out = pymk.score(
        V,
        [
            c(2, mutuals=0, company_id=10, company_name="Kodama Labs"),
            c(3, mutuals=12),
            c(4, mutuals=1),
            c(5, mutuals=0, city_id=99),
        ],
        PymkWeights(),
    )
    assert [r.candidate.id for r in out] == [3, 4, 2, 5]
    assert out[0].score == round(math.log1p(12), 4) and out[0].degree == 2
    assert out[2].degree is None and out[2].reasons == ["Also at Kodama Labs"]
    assert out[3].score == 0.0 and out[3].reasons == []


def test_reasons_match_search_phrasing_strongest_first():
    r = pymk.score(
        V,
        [c(2, mutuals=1, school_id=20, school_name="UCR", city_id=30, city_name="Heredia")],
        PymkWeights(),
    )[0]
    assert r.reasons == ["1 mutual connection", "Studied at UCR", "Near you (Heredia)"]
    assert set(r.breakdown) == {"mutuals", "same_school", "same_city", "total"}


def test_pop_is_a_small_tiebreaker():
    a, b = pymk.score(V, [c(2, mutuals=3), c(3, mutuals=3, pop=1.0)], PymkWeights())
    assert a.candidate.id == 3 and round(a.score - b.score, 4) == 0.1


def test_weights_override_from_mapping_ignores_unknown_keys():
    w = PymkWeights.from_mapping({"same_company": "2", "nope": 1})
    assert w.same_company == 2.0 and w.mutuals == 1.0


def test_normalize_pop_log_scales_against_max():
    assert normalize_pop([0.0, 0.0]) == [0.0, 0.0]
    out = normalize_pop([0.0, 3.0, 15.0])
    assert out[0] == 0.0 and out[2] == 1.0 and out[1] == 0.5  # ln(4) / ln(16)


# --- query builders -------------------------------------------------------------------


def test_suggestion_filter_is_public_only_and_excludes_self_and_known():
    f = queries.suggestion_filter(1, {5, 3})
    assert f["bool"]["filter"] == [{"term": {"is_private": False}}]
    assert f["bool"]["must_not"] == [{"terms": {"id": [1, 3, 5]}}]


def test_cold_start_needs_company_or_school():
    allowed = queries.suggestion_filter(1, set())
    assert queries.cold_start_query(allowed, None, None, 100) is None
    q = queries.cold_start_query(allowed, 10, None, 100)
    assert q is not None and q["size"] == 100 and q["sort"] == ["_score", {"id": "asc"}]
    should = q["query"]["bool"]["should"]
    assert should == [{"constant_score": {"filter": {"term": {"company_id": 10}}, "boost": 0.6}}]
    assert q["query"]["bool"]["filter"] == [allowed]


def test_docs_by_ids_keeps_privacy_filter():
    allowed = queries.suggestion_filter(1, set())
    q = queries.docs_by_ids_query([4, 2], allowed)
    assert q["size"] == 2
    assert q["query"]["bool"]["filter"] == [{"terms": {"id": [4, 2]}}, allowed]
