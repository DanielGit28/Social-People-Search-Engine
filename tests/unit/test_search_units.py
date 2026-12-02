import pytest

from api.client_ip import client_ip
from api.search_service import decode_cursor, encode_cursor, normalize_query
from core.errors import Invalid
from core.search.queries import privacy_filter, search_query, typeahead_query


def test_privacy_filter_shape():
    f = privacy_filter(1, [2, 3], [9])["bool"]
    visible = f["filter"][0]["bool"]
    assert visible["minimum_should_match"] == 1
    assert {"terms": {"id": [2, 3]}} in visible["should"]
    assert {"term": {"is_private": False}} in visible["should"]
    assert {"terms": {"id": [9]}} in f["must_not"] and {"term": {"id": 1}} in f["must_not"]


def test_privacy_filter_anonymous_sees_only_public():
    f = privacy_filter(None, [], [])["bool"]
    assert f["filter"][0]["bool"]["should"] == [{"term": {"is_private": False}}]
    assert f["must_not"] == []


def test_typeahead_requires_every_word_and_folds_through_analyzer():
    body = typeahead_query("  jose rodri ", privacy_filter(None, [], []))
    clauses = body["query"]["bool"]["should"]
    prefix = clauses[0]["match"]["full_name.prefix"]
    assert prefix["query"] == "jose rodri" and prefix["operator"] == "and"
    fuzzy = clauses[1]["match"]["full_name"]
    assert fuzzy["fuzziness"] == "AUTO" and fuzzy["operator"] == "and"
    assert not any("fuzzy" in c for c in clauses), "no raw fuzzy term queries"
    assert body["size"] == 50 and body["query"]["bool"]["filter"]


def test_search_filters_and_browse_mode():
    p = privacy_filter(None, [], [])
    body = search_query("", p, company_id=7, city_id=None)
    assert body["query"]["bool"]["must"] == [{"match_all": {}}]
    assert {"term": {"company_id": 7}} in body["query"]["bool"]["filter"]
    assert all("city_id" not in str(f) for f in body["query"]["bool"]["filter"][1:])
    assert search_query("data", p)["size"] == 200


def test_cursor_roundtrip_and_rejects_garbage():
    assert decode_cursor(encode_cursor(40, 7)) == (40, 7)
    assert decode_cursor(None) == (0, None)
    for bad in ("garbage", encode_cursor(-1), encode_cursor(10_000)):
        with pytest.raises(Invalid):
            decode_cursor(bad)


def test_normalize_query_for_cache_keys():
    assert normalize_query("  María   RODRÍGUEZ ") == "maria rodriguez"


@pytest.mark.parametrize(
    ("headers", "peer", "trust", "expected"),
    [
        ({}, "10.0.0.5", False, "10.0.0.5"),
        ({"cloudfront-viewer-address": "203.0.113.7:51234"}, "13.1.1.1", True, "203.0.113.7"),
        ({"cloudfront-viewer-address": "[2001:db8::1]:443"}, "13.1.1.1", True, "2001:db8::1"),
        ({"x-forwarded-for": "1.1.1.1, 198.51.100.9"}, "13.1.1.1", True, "198.51.100.9"),
        ({"cloudfront-viewer-address": "203.0.113.7:1"}, "10.0.0.5", False, "10.0.0.5"),
        ({"x-forwarded-for": "not-an-ip"}, "10.0.0.5", True, "10.0.0.5"),
    ],
)
def test_client_ip(headers, peer, trust, expected):
    assert client_ip(headers, peer, trust) == expected


def test_facets_count_whole_list_most_common_first():
    from core.search.results import facets

    items = [
        {
            "company_id": 1,
            "company": "Kodama",
            "school_id": None,
            "school": None,
            "city_id": 9,
            "city": "Heredia",
        },
        {
            "company_id": 2,
            "company": "Andes",
            "school_id": 5,
            "school": "UCR",
            "city_id": 9,
            "city": "Heredia",
        },
        {
            "company_id": 1,
            "company": "Kodama",
            "school_id": 5,
            "school": "UCR",
            "city_id": 8,
            "city": "Alajuela",
        },
    ]
    f = facets(items, per_dimension=1)
    assert f["company"] == [{"id": 1, "name": "Kodama", "count": 2}]
    assert f["school"] == [{"id": 5, "name": "UCR", "count": 2}]
    assert f["city"] == [{"id": 9, "name": "Heredia", "count": 2}]
    assert facets([])["company"] == []
