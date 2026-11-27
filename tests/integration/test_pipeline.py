"""P2 'done when': freshness, trace propagation, graph state, replay idempotency.

Requires `make up && make seed`. Each test creates its own users, so personas stay clean.
"""

import hashlib
import json
import os
import subprocess
import time
import uuid
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from opensearchpy import OpenSearch, helpers
from redis import Redis

pytestmark = pytest.mark.integration

API = os.environ.get("API_URL", "http://localhost:8000")
OS = OpenSearch(hosts=[os.environ.get("OPENSEARCH_URL", "http://localhost:9200")])
REDIS = Redis.from_url(os.environ.get("REDIS_URL", "redis://localhost:6380/0"))
FRESHNESS_SLO_S = 5.0


def wait_until(predicate: Callable[[], object], timeout: float = 10.0) -> float:
    """Poll until truthy. Exceptions count as "not yet" (e.g. doc not indexed yet)."""
    start = time.monotonic()
    last: Exception | None = None
    while time.monotonic() - start < timeout:
        try:
            if predicate():
                return time.monotonic() - start
        except Exception as exc:
            last = exc
        time.sleep(0.1)
    raise AssertionError(f"condition not met within {timeout}s (last error: {last!r})")


def api(
    method: str, path: str, viewer: int | None = None, trace: str | None = None, **kwargs: Any
) -> httpx.Response:
    headers = {}
    if viewer is not None:
        headers["X-Viewer-Id"] = str(viewer)
    if trace:
        headers["X-Request-ID"] = trace
    return httpx.request(method, f"{API}{path}", headers=headers, timeout=10, **kwargs)


def new_user(**fields: Any) -> int:
    handle = f"it.{uuid.uuid4().hex[:12]}"
    r = api("POST", "/v1/users", json={"handle": handle, "full_name": "Test Person", **fields})
    assert r.status_code == 201, r.text
    return int(r.json()["id"])


def searchable(query: dict[str, Any]) -> Callable[[], bool]:
    """True once a *search* (not a realtime GET) sees the document."""
    return lambda: OS.search(index="people", body={"query": query})["hits"]["total"]["value"] > 0


def doc(user_id: int) -> dict[str, Any]:
    source: dict[str, Any] = OS.get(index="people", id=str(user_id))["_source"]
    return source


def test_created_and_patched_users_are_searchable_within_slo():
    uid = new_user()
    wait_until(searchable({"term": {"id": uid}}), FRESHNESS_SLO_S)

    marker = f"zq{uuid.uuid4().hex[:8]}"  # a token nothing else contains
    r = api("PATCH", f"/v1/users/{uid}", viewer=uid, json={"headline": f"Now at {marker}"})
    assert r.status_code == 200, r.text
    elapsed = wait_until(searchable({"match": {"headline": marker}}), FRESHNESS_SLO_S)
    assert elapsed < FRESHNESS_SLO_S


def _trace_services(trace: str) -> set[str]:
    out = subprocess.run(
        ["docker", "compose", "logs", "--no-color", "--no-log-prefix", "--since", "2m"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    services = set()
    for line in out.splitlines():
        if trace in line and line.startswith("{"):
            services.add(json.loads(line)["service"])
    return services


def test_one_trace_id_spans_api_relay_and_consumers():
    uid = new_user()
    trace = f"it-trace-{uuid.uuid4().hex[:12]}"
    r = api("PATCH", f"/v1/users/{uid}", viewer=uid, trace=trace, json={"title": "Traced"})
    assert r.headers["x-request-id"] == trace
    expected = {"api", "outbox-relay", "indexer", "graph-worker"}
    wait_until(lambda: _trace_services(trace) >= expected, 15)


def test_connection_updates_index_counts_and_redis_sets():
    a, b = new_user(), new_user()
    r = api("POST", "/v1/connections", viewer=a, json={"user_id": a, "other_id": b})
    assert r.json()["created"] is True
    wait_until(lambda: doc(a)["connection_count"] == 1 and doc(b)["connection_count"] == 1)
    wait_until(
        lambda: REDIS.sismember(f"conn:{a}", str(b)) and REDIS.sismember(f"conn:{b}", str(a))
    )

    # Idempotent at the API: a second POST creates nothing and emits nothing.
    assert (
        api("POST", "/v1/connections", viewer=a, json={"user_id": a, "other_id": b}).json()[
            "created"
        ]
        is False
    )

    r = api("DELETE", "/v1/connections", viewer=b, json={"user_id": a, "other_id": b})
    assert r.json()["deleted"] is True
    wait_until(lambda: doc(a)["connection_count"] == 0 and doc(b)["connection_count"] == 0)
    wait_until(lambda: not REDIS.sismember(f"conn:{a}", str(b)))


def test_block_applies_to_redis_immediately_and_removes_connection():
    a, b = new_user(), new_user()
    api("POST", "/v1/connections", viewer=a, json={"user_id": a, "other_id": b})
    wait_until(lambda: REDIS.sismember(f"conn:{a}", str(b)))

    r = api("POST", "/v1/blocks", viewer=a, json={"blocked_id": b})
    assert r.json() == {"blocked_id": b, "created": True, "connection_removed": True}
    # No waiting: the API applied it synchronously.
    assert REDIS.sismember(f"blk:{a}", str(b)) and REDIS.sismember(f"blk:{b}", str(a))
    assert not REDIS.sismember(f"conn:{a}", str(b))

    r = api("POST", "/v1/connections", viewer=b, json={"user_id": b, "other_id": a})
    assert r.status_code == 403
    wait_until(lambda: doc(a)["connection_count"] == 0)


def test_write_errors_are_problem_json():
    uid = new_user()
    cases = [
        (api("PATCH", f"/v1/users/{uid}", json={"title": "x"}), 401),
        (api("PATCH", f"/v1/users/{uid}", viewer=uid + 1, json={"title": "x"}), 403),
        (api("PATCH", f"/v1/users/{uid}", viewer=uid, json={"company_id": 10**9}), 422),
        (api("PATCH", f"/v1/users/{uid}", viewer=uid, json={"nope": 1}), 422),
        (api("POST", "/v1/connections", viewer=uid, json={"user_id": uid, "other_id": uid}), 422),
        (api("POST", "/v1/connections", viewer=uid, json={"user_id": uid, "other_id": 10**9}), 404),
    ]
    for r, status in cases:
        assert r.status_code == status, (status, r.text)
        assert r.headers["content-type"].startswith("application/problem+json")
        assert r.json()["status"] == status


# ---------------------------------------------------------------- replay idempotency


def _index_fingerprint() -> str:
    h = hashlib.sha256()
    hits = helpers.scan(
        OS, index="people", query={"query": {"match_all": {}}}, version=True, preserve_order=False
    )
    for hit in sorted(hits, key=lambda x: int(x["_id"])):
        h.update(json.dumps([hit["_id"], hit["_version"], hit["_source"]], sort_keys=True).encode())
    return h.hexdigest()


def _graph_fingerprint() -> str:
    """conn:/blk:/feat: contents. ver:* is excluded on purpose: replays may bump cache
    versions, which only invalidates caches (harmless) and changes no graph state."""
    h = hashlib.sha256()
    for pattern in ("conn:*", "blk:*", "feat:*"):
        for key in sorted(REDIS.scan_iter(pattern, count=5000)):
            kind = REDIS.type(key)
            if kind == b"set":
                value: Any = sorted(REDIS.smembers(key))
            else:
                value = sorted(REDIS.hgetall(key).items())
            h.update(repr((key, value)).encode())
    return h.hexdigest()


def _replay(worker: str) -> None:
    group = f"replay-{worker}-{uuid.uuid4().hex[:8]}"  # fresh group => starts at offset 0
    subprocess.run(
        [
            "docker",
            "compose",
            "run",
            "--rm",
            "--no-deps",
            "-T",
            worker,
            "python",
            "-m",
            "workers",
            worker,
            "--group",
            group,
            "--exit-when-idle",
            "8",
        ],
        check=True,
        capture_output=True,
        timeout=180,
    )


def test_replaying_topics_from_offset_zero_changes_nothing():
    # Make sure there is history to replay, and that live consumers have caught up.
    a, b = new_user(), new_user()
    api("POST", "/v1/connections", viewer=a, json={"user_id": a, "other_id": b})
    api("PATCH", f"/v1/users/{a}", viewer=a, json={"title": "Before replay"})
    api("POST", "/v1/blocks", viewer=b, json={"blocked_id": a})
    wait_until(lambda: doc(a)["title"] == "Before replay" and doc(a)["connection_count"] == 0)
    wait_until(
        lambda: REDIS.sismember(f"blk:{a}", str(b)) and not REDIS.sismember(f"conn:{a}", str(b))
    )
    time.sleep(2)

    before = (_index_fingerprint(), _graph_fingerprint())
    _replay("indexer")
    _replay("graph-worker")
    after = (_index_fingerprint(), _graph_fingerprint())
    assert before == after
