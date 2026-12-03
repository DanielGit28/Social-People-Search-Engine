"""S1 hybrid search against the live stack: vectors are indexed on write, and mode=hybrid
keeps every filter and privacy rule on the k-NN side too."""

from typing import Any

import pytest

from tests.integration.test_pipeline import api, doc, new_user, wait_until
from tests.integration.test_search import token

pytestmark = pytest.mark.integration


def hybrid(viewer: int | None, q: str, **params: Any) -> dict[str, Any]:
    r = api("GET", "/v1/search", viewer=viewer, params={"q": q, "mode": "hybrid", **params})
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def test_indexer_embeds_new_and_updated_profiles():
    uid = new_user(title="Backend Engineer", headline="Kafka and Postgres")
    wait_until(lambda: len(doc(uid)["embedding"]) == 256)
    before = doc(uid)["embedding"]

    r = api("PATCH", f"/v1/users/{uid}", viewer=uid, json={"title": "Product Designer"})
    assert r.status_code == 200, r.text
    wait_until(lambda: doc(uid)["title"] == "Product Designer")
    assert doc(uid)["embedding"] != before  # re-embedded from the new text


def test_hybrid_mode_finds_descriptive_queries_and_applies_filters_to_both_sides():
    body = hybrid(1, "backend engineers", city_id=2, limit=20)
    assert body["mode"] == "hybrid" and body["items"]
    assert {i["city_id"] for i in body["items"]} == {2}  # k-NN never escapes the filter
    assert all("backend" in (i["title"] or "").lower() for i in body["items"][:5])


def test_private_profile_hidden_in_hybrid_mode_unless_connected():
    name = token()
    private = new_user(full_name=f"{name} Hidden", title="Backend Engineer", is_private=True)
    friend, stranger = new_user(), new_user()
    wait_until(lambda: "embedding" in doc(private))
    api("POST", "/v1/connections", viewer=friend, json={"user_id": friend, "other_id": private})

    wait_until(lambda: private in {i["id"] for i in hybrid(friend, name)["items"]})
    assert private not in {i["id"] for i in hybrid(stranger, name, limit=50)["items"]}
    assert private not in {i["id"] for i in hybrid(None, name, limit=50)["items"]}
