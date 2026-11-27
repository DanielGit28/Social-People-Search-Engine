from datetime import UTC, datetime, timedelta

import pytest

from core import graph
from core.events import Envelope, dlq, pair_key
from core.search.documents import bulk_index_action, to_doc
from core.search.index import MAPPINGS, SETTINGS
from workers.runtime import Received, process_batch


class FakeMsg:
    def __init__(self, value: bytes | None, offset: int = 0, topic: str = "users.changed"):
        self._value, self._offset, self._topic = value, offset, topic

    def value(self) -> bytes | None:
        return self._value

    def key(self) -> bytes:
        return b"1"

    def topic(self) -> str:
        return self._topic

    def partition(self) -> int:
        return 0

    def offset(self) -> int:
        return self._offset


def env(user_id: int) -> bytes:
    return Envelope(event_type="user.updated", payload={"user_id": user_id}).to_bytes()


def run(msgs, handle):
    dead: list[tuple[str, str]] = []
    sleeps: list[float] = []
    process_batch(msgs, handle, lambda t, k, v, reason: dead.append((t, reason)), sleeps.append)
    return dead, sleeps


def test_successful_batch_is_handled_once():
    seen: list[list[int]] = []
    dead, sleeps = run(
        [FakeMsg(env(1)), FakeMsg(env(2), 1)],
        lambda b: seen.append([r.envelope.payload["user_id"] for r in b]),
    )
    assert seen == [[1, 2]] and dead == [] and sleeps == []


def test_transient_failure_is_retried_with_backoff():
    calls = {"n": 0}

    def flaky(batch: list[Received]) -> None:
        calls["n"] += 1
        if calls["n"] < 3:
            raise ConnectionError("db blip")

    dead, sleeps = run([FakeMsg(env(1))], flaky)
    assert calls["n"] == 3 and dead == [] and sleeps == [0.2, 0.5]


def test_poison_message_is_isolated_to_the_dlq():
    handled: list[int] = []

    def handle(batch: list[Received]) -> None:
        ids = [r.envelope.payload["user_id"] for r in batch]
        if 666 in ids:
            raise ValueError("poison")
        handled.extend(ids)

    dead, sleeps = run([FakeMsg(env(1)), FakeMsg(env(666), 1), FakeMsg(env(2), 2)], handle)
    assert handled == [1, 2]
    assert len(dead) == 1 and "poison" in dead[0][1]
    assert sleeps == [0.2, 0.5, 1.0]


def test_undecodable_message_goes_straight_to_dlq():
    handled: list[int] = []
    dead, _ = run(
        [FakeMsg(b"not json"), FakeMsg(None, 1), FakeMsg(env(1), 2)],
        lambda b: handled.extend(r.envelope.payload["user_id"] for r in b),
    )
    assert handled == [1]
    assert [d[1].split(":")[0] for d in dead] == ["undecodable", "undecodable"]


def test_envelope_roundtrip_and_age():
    e = Envelope(event_type="connection.created", trace_id="t1", payload={"user_id": 1})
    back = Envelope.from_bytes(e.to_bytes())
    assert back == e and back.schema_version == 1
    assert e.age_ms(e.occurred_at + timedelta(milliseconds=250)) == 250.0
    with pytest.raises(ValueError):
        Envelope.from_bytes(b'{"event_type": "nope", "payload": {}}')


def test_pair_key_and_dlq_names():
    assert pair_key(9, 3) == pair_key(3, 9) == 3
    assert dlq("users.changed") == "users.changed.dlq"


ROW = {
    "id": 7,
    "handle": "ana",
    "full_name": "Ana",
    "headline": "h",
    "title": "t",
    "company_id": 1,
    "company_name": "Kodama Labs",
    "school_id": None,
    "school_name": None,
    "city_id": 2,
    "city_name": "Heredia",
    "country": "Costa Rica",
    "lat": 9.9,
    "lon": -84.1,
    "is_private": False,
    "connection_count": 3,
    "version": 5,
}


def test_to_doc_drops_nulls_and_builds_geo_point():
    d = to_doc(ROW)
    assert d["location"] == {"lat": 9.9, "lon": -84.1}
    assert "school_id" not in d and "school_name" not in d
    assert set(d) <= set(MAPPINGS["properties"]), "doc fields must exist in the strict mapping"


def test_bulk_action_uses_external_version():
    a = bulk_index_action("people", to_doc(ROW))
    assert a["version"] == 5 and a["version_type"] == "external" and a["_id"] == "7"


def test_mapping_has_no_popularity_and_folds_accents():
    assert "popularity" not in MAPPINGS["properties"]
    assert "asciifolding" in SETTINGS["analysis"]["analyzer"]["name_text"]["filter"]


class FakePipe:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def __getattr__(self, name: str):
        return lambda *a, **k: self.calls.append((name, *a, *k.values()))


def test_graph_commands_touch_both_sides_and_bump_versions():
    p = FakePipe()
    graph.queue_connection_state(p, 1, 2, connected=True)
    assert p.calls == [
        ("sadd", "conn:1", 2),
        ("sadd", "conn:2", 1),
        ("incr", "ver:1"),
        ("incr", "ver:2"),
    ]
    p = FakePipe()
    graph.queue_block_state(p, 1, 2, blocked=False)
    assert [c[0] for c in p.calls] == ["srem", "srem", "incr", "incr"]
    p = FakePipe()
    graph.queue_features(p, 3, {"company_id": 1, "school_id": None, "city_id": 2})
    assert p.calls == [
        ("delete", "feat:3"),
        ("hset", "feat:3", {"company_id": 1, "city_id": 2}),
        ("incr", "ver:3"),
    ]


def test_occurred_at_is_timezone_aware():
    assert Envelope(event_type="user.created", payload={}).occurred_at.tzinfo == UTC
    assert isinstance(datetime.now(UTC), datetime)
