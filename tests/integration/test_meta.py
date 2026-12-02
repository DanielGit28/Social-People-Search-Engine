"""P5 backend support: live pipeline feed, reference lookup, search facets."""

import pytest

from tests.integration.test_pipeline import api, new_user, wait_until

pytestmark = pytest.mark.integration


def test_recent_events_shows_a_write_flowing_through_the_pipeline():
    uid = new_user()
    trace = f"it-feed-{uid}"
    api("PATCH", f"/v1/users/{uid}", viewer=uid, trace=trace, json={"title": "Feed"})

    def stages() -> set[str]:
        events = api("GET", "/v1/debug/recent-events").json()
        return {e["stage"] for e in events if e["trace_id"] == trace}

    wait_until(lambda: {"relayed", "indexed"} <= stages(), 10)
    assert len(api("GET", "/v1/debug/recent-events", params={"limit": 3}).json()) == 3


def test_reference_lookup_is_accent_insensitive_prefix_first():
    rows = api("GET", "/v1/reference/cities", params={"q": "san jose"}).json()
    assert rows and rows[0]["name"] == "San José"
    companies = api("GET", "/v1/reference/companies", params={"q": "kodama", "limit": 50}).json()
    assert any(c["name"] == "Kodama Labs" for c in companies)
    assert all("kodama" in c["name"].lower() for c in companies)
    assert api("GET", "/v1/reference/planets").status_code == 422


def test_search_returns_facets_ids_and_query_hash():
    body = api("GET", "/v1/search", params={"q": "maria", "limit": 5}).json()
    assert len(body["query_hash"]) == 12
    assert set(body["facets"]) == {"company", "school", "city"}
    top = body["facets"]["city"][0]
    filtered = api("GET", "/v1/search", params={"q": "maria", "city_id": top["id"]}).json()
    assert filtered["items"] and all(i["city_id"] == top["id"] for i in filtered["items"])
