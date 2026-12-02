"""P3 read path against the live stack: privacy, blocks, caching, profiles."""

import uuid
from typing import Any

import pytest

from tests.integration.test_pipeline import api, doc, new_user, wait_until

pytestmark = pytest.mark.integration


def token() -> str:
    return f"Zq{uuid.uuid4().hex[:10]}"  # a name nothing else matches


def ids(viewer: int | None, q: str, endpoint: str = "typeahead") -> list[int]:
    r = api("GET", f"/v1/{endpoint}", viewer=viewer, params={"q": q, "limit": 20})
    assert r.status_code == 200, r.text
    return [i["id"] for i in r.json()["items"]]


def items(viewer: int | None, q: str, **params: Any) -> dict[str, Any]:
    r = api("GET", "/v1/typeahead", viewer=viewer, params={"q": q, "debug": 1, **params})
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def test_private_profile_visible_only_to_first_degree():
    name = token()
    private = new_user(full_name=f"{name} Hidden", is_private=True)
    friend, stranger = new_user(), new_user()
    wait_until(lambda: doc(private)["is_private"] is True)  # indexed
    assert private not in ids(friend, name) and private not in ids(stranger, name)

    api("POST", "/v1/connections", viewer=friend, json={"user_id": friend, "other_id": private})
    wait_until(lambda: private in ids(friend, name))  # conn:{friend} updated -> visible
    assert private not in ids(stranger, name)
    assert private not in ids(None, name)  # anonymous: public only

    assert api("GET", f"/v1/users/{private}", viewer=friend).status_code == 200
    assert api("GET", f"/v1/users/{private}", viewer=stranger).status_code == 404
    assert api("GET", f"/v1/users/{private}", viewer=private).status_code == 200


def test_block_hides_both_directions_on_the_very_next_request():
    name_a, name_b = token(), token()
    a, b = new_user(full_name=f"{name_a} Alpha"), new_user(full_name=f"{name_b} Beta")
    wait_until(lambda: b in ids(a, name_b) and a in ids(b, name_a))
    ids(a, name_b)  # warm a's cache with b in it

    r = api("POST", "/v1/blocks", viewer=b, json={"blocked_id": a})
    assert r.status_code == 200
    # No waiting: Redis was updated in the request and ver:{a} bumped (cache invalidated).
    assert b not in ids(a, name_b) and a not in ids(b, name_a)
    assert b not in ids(a, name_b, "search")
    assert api("GET", f"/v1/users/{b}", viewer=a).status_code == 404


def test_cache_hit_then_invalidated_by_graph_change():
    name = token()
    target, viewer = new_user(full_name=f"{name} Gamma"), new_user()
    wait_until(lambda: target in ids(viewer, name) and doc(viewer))  # both users indexed

    # Back-to-back identical requests hit the cache. Retried because trailing pipeline events
    # (e.g. from earlier tests) can bump gen:index / ver:{viewer} between the two calls, which
    # correctly yields a miss.
    def cache_hit() -> bool:
        first, second = items(viewer, name), items(viewer, name)
        return bool(second["cache_hit"] and second["items"] == first["items"])

    wait_until(cache_hit)
    api("POST", "/v1/connections", viewer=viewer, json={"user_id": viewer, "other_id": target})
    wait_until(lambda: items(viewer, name)["items"][0]["degree"] == 1)  # new ver -> fresh result


def test_response_shape_and_debug():
    name = token()
    uid, viewer = new_user(full_name=f"{name} Delta", title="Platform Engineer"), new_user()
    wait_until(lambda: uid in ids(viewer, name))
    plain = api("GET", "/v1/typeahead", viewer=viewer, params={"q": name}).json()
    assert "timings" not in plain and "score_breakdown" not in plain["items"][0]
    debug = items(viewer, name)
    assert {"total_ms", "redis_ms"} <= set(debug["timings"]) and debug["trace_id"]
    item = debug["items"][0]
    assert {
        "id",
        "full_name",
        "degree",
        "mutual_count",
        "reasons",
        "score",
        "score_breakdown",
    } <= set(item)


def test_personas_endpoint_lists_viewer_ids():
    personas = api("GET", "/v1/demo/personas").json()
    assert [p["handle"] for p in personas] == [
        "ana.backend",
        "luis.design",
        "sofia.data",
        "marco.founder",
        "newbie",
    ]
    assert all(isinstance(p["id"], int) and p["blurb"] for p in personas)
