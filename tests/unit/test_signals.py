from datetime import UTC, date, datetime, timedelta, timezone

from fastapi.testclient import TestClient

from api.deps import signals_producer
from api.main import create_app
from core.config import Settings
from core.events import Envelope
from tests.unit.test_api_ops import FakeClients
from workers.runtime import Runner
from workers.signals_worker import SignalsWorker, day_key, window_days

# --- signals-worker (pure parts) ------------------------------------------------------


def test_window_is_seven_days_newest_first():
    days = window_days(date(2026, 3, 2))
    assert days[0] == "20260302" and days[-1] == "20260224" and len(days) == 7


def test_day_key_uses_utc():
    late_evening_cr = datetime(2026, 3, 1, 22, 0, tzinfo=timezone(timedelta(hours=-6)))
    assert day_key(late_evening_cr) == "20260302"


class StubRedis:
    def register_script(self, _src: str):
        return None


def test_pop_rebuilds_at_start_then_on_interval():
    now = {"t": 0.0}
    worker = SignalsWorker(StubRedis(), rebuild_every_s=60, clock=lambda: now["t"])  # type: ignore[arg-type]
    rebuilds: list[float] = []

    def fake_rebuild(today: date | None = None) -> dict:
        rebuilds.append(now["t"])
        return {}

    worker.rebuild_pop = fake_rebuild  # type: ignore[method-assign]
    for t in (0, 30, 59.9, 60, 90, 125):
        now["t"] = t
        worker.tick()
    assert rebuilds == [0, 60, 125]


def test_failing_tick_never_kills_the_consumer_loop():
    def boom() -> None:
        raise ConnectionError("redis down")

    Runner._run_tick(boom)  # logs, doesn't raise


# --- API --------------------------------------------------------------------------------


class FakeProducer:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    def produce(self, topic: str, key: bytes, value: bytes, headers, on_delivery) -> None:
        self.sent.append({"topic": topic, "key": key, "env": Envelope.from_bytes(value)})

    def poll(self, _t: float) -> int:
        return 0

    def flush(self, _t: float) -> int:
        return 0


def api(producer: FakeProducer) -> TestClient:
    app = create_app(Settings(env="test"), clients=FakeClients())  # type: ignore[arg-type]
    app.dependency_overrides[signals_producer] = lambda: producer
    return TestClient(app)


def test_click_goes_to_search_events_keyed_by_viewer_with_trace():
    p = FakeProducer()
    with api(p) as c:
        r = c.post(
            "/v1/events/search",
            json={"type": "click", "query_hash": "abc123", "result_id": 42, "position": 0},
            headers={"X-Viewer-Id": "7", "X-Request-ID": "trace-signals-1"},
        )
    assert r.status_code == 202 and r.json()["accepted"] is True
    [sent] = p.sent
    env = sent["env"]
    assert sent["topic"] == "search.events" and sent["key"] == b"7"
    assert env.event_type == "search.click" and env.trace_id == "trace-signals-1"
    assert env.payload == {
        "viewer_id": 7,
        "type": "click",
        "query_hash": "abc123",
        "result_id": 42,
        "position": 0,
    }
    assert env.occurred_at <= datetime.now(UTC)


def test_bad_search_event_is_rejected():
    p = FakeProducer()
    with api(p) as c:
        r = c.post(
            "/v1/events/search",
            json={"type": "like", "query_hash": "abc", "result_id": 42, "position": 0},
        )
    assert r.status_code == 422 and p.sent == []


def test_pymk_is_private_to_its_owner():
    with api(FakeProducer()) as c:
        r = c.get("/v1/users/5/pymk", headers={"X-Viewer-Id": "6"})
        anon = c.get("/v1/users/5/pymk")
    assert r.status_code == 403 and anon.status_code == 401
