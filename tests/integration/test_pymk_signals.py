"""P4 'done when': PYMK updates for both users after a connection, cold start for `newbie`,
clicks change `pop:7d`. Requires `make up && make seed`. Uses fresh users except for the
read-only `newbie` check, so personas stay clean.
"""

import json
from datetime import UTC, datetime
from typing import Any

import pytest

from tests.integration.test_pipeline import REDIS, api, new_user, searchable, wait_until

pytestmark = pytest.mark.integration

PYMK_SLO_S = 60.0
POP_WAIT_S = 75.0  # rebuild interval (60 s default) + slack


def pymk(user_id: int, **params: Any) -> dict[str, Any]:
    r = api("GET", f"/v1/users/{user_id}/pymk", viewer=user_id, params=params)
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def ids(result: dict[str, Any]) -> list[int]:
    return [item["id"] for item in result["items"]]


def details(user_id: int) -> dict[str, str]:
    raw: dict[bytes, bytes] = REDIS.hgetall(f"pymk:r:{user_id}")  # type: ignore[assignment]
    return {k.decode(): v.decode() for k, v in raw.items()}


def connect(viewer: int, other: int) -> None:
    r = api("POST", "/v1/connections", viewer=viewer, json={"user_id": viewer, "other_id": other})
    assert r.status_code == 200 and r.json()["created"] is True, r.text


def indexed(*user_ids: int) -> None:
    for uid in user_ids:
        wait_until(searchable({"term": {"id": uid}}), 10)


def test_newbie_gets_cold_start_suggestions_with_reasons():
    personas = {p["handle"]: p for p in api("GET", "/v1/demo/personas").json()}
    newbie = personas["newbie"]["id"]
    result = pymk(newbie, limit=10)
    assert len(result["items"]) == 10
    for item in result["items"]:
        assert item["id"] != newbie and item["is_private"] is False and item["degree"] is None
        assert any(r.startswith(("Also at", "Studied at")) for r in item["reasons"]), item
        assert "score_breakdown" not in item
    # A second read is served from the stored list (not recomputed).
    assert pymk(newbie)["source"] == "stored"


def test_connection_updates_both_users_pymk_and_marks_friends_stale():
    x, y, f = new_user(), new_user(), new_user()
    indexed(x, y, f)
    connect(y, f)
    wait_until(lambda: REDIS.sismember(f"conn:{y}", str(f)))
    before_x, before_y = pymk(x), pymk(y)  # stored lists exist before the change
    assert f not in ids(before_x)

    connect(x, y)

    def refreshed(uid: int, previous: str) -> bool:
        d = details(uid)
        return d.get("_trigger") == "event" and d.get("_at", "") > previous

    elapsed = wait_until(
        lambda: refreshed(x, before_x["computed_at"]) and refreshed(y, before_y["computed_at"]),
        PYMK_SLO_S,
    )
    assert elapsed < PYMK_SLO_S

    after_x = pymk(x, debug=1)
    assert after_x["source"] == "stored"
    [suggested] = [i for i in after_x["items"] if i["id"] == f]
    assert suggested["degree"] == 2 and suggested["mutual_count"] == 1
    assert suggested["reasons"][0] == "1 mutual connection"
    assert "score_breakdown" in suggested
    assert y not in ids(after_x)  # now a connection: never suggested

    # y's friend f was marked stale; its next read recomputes and suggests x (via y).
    assert REDIS.sismember("pymk:stale", str(f))
    after_f = pymk(f)
    assert after_f["source"] == "lazy" and x in ids(after_f)


def test_blocked_user_disappears_from_stored_pymk_on_next_read():
    x, y, f = new_user(), new_user(), new_user()
    indexed(x, y, f)
    connect(y, f)
    connect(x, y)
    wait_until(lambda: f in ids(pymk(x)), PYMK_SLO_S)
    r = api("POST", "/v1/blocks", viewer=x, json={"blocked_id": f})
    assert r.status_code == 200, r.text
    assert f not in ids(pymk(x))  # read-time filter; no recompute needed


def test_clicks_count_daily_and_roll_into_pop_7d():
    target = new_user()
    day = f"clicks:d:{datetime.now(UTC):%Y%m%d}"
    before = float(REDIS.zscore(day, str(target)) or 0)
    for pos in (0, 3):
        r = api(
            "POST",
            "/v1/events/search",
            viewer=target + 1,
            json={"type": "click", "query_hash": "itq", "result_id": target, "position": pos},
        )
        assert r.status_code == 202 and r.json()["accepted"] is True, r.text
    impression = {"type": "impression", "query_hash": "itq", "result_id": target, "position": 0}
    assert api("POST", "/v1/events/search", json=impression).status_code == 202

    wait_until(lambda: float(REDIS.zscore(day, str(target)) or 0) == before + 2, 15)
    assert REDIS.ttl(day) > 0
    wait_until(lambda: float(REDIS.zscore("pop:7d", str(target)) or 0) >= 2, POP_WAIT_S)

    feed = [json.loads(e) for e in REDIS.lrange("events:recent", 0, -1)]
    assert any(e["stage"] == "signals" and e["key"] == target for e in feed)
