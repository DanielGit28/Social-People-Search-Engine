from fastapi.testclient import TestClient

from api.main import create_app
from api.middleware import resolve_trace_id
from core.config import Settings


class FakeClients:
    def __init__(self, failing: set[str] | None = None) -> None:
        self.failing = failing or set()
        self.closed = False
        self.engine = None

    def health_checks(self, timeout_s: float):
        def make(name: str):
            async def check() -> None:
                if name in self.failing:
                    raise ConnectionError(f"{name} down")

            return check

        return {n: make(n) for n in ("postgres", "redis", "opensearch", "kafka")}

    async def close(self) -> None:
        self.closed = True


def client(failing: set[str] | None = None) -> TestClient:
    return TestClient(create_app(Settings(env="test"), clients=FakeClients(failing)))  # type: ignore[arg-type]


def test_health():
    with client() as c:
        r = c.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_ready_all_green():
    with client() as c:
        r = c.get("/ready")
    assert r.status_code == 200
    assert set(r.json()["checks"].values()) == {"ok"}


def test_ready_reports_failing_dependency():
    with client(failing={"kafka"}) as c:
        r = c.get("/ready")
    assert r.status_code == 503
    body = r.json()
    assert body["status"] == "degraded"
    assert body["checks"]["kafka"].startswith("error: ConnectionError")
    assert body["checks"]["postgres"] == "ok"


def test_trace_id_is_echoed_or_generated():
    with client() as c:
        echoed = c.get("/health", headers={"X-Request-ID": "trace-12345678"})
        generated = c.get("/health")
    assert echoed.headers["x-request-id"] == "trace-12345678"
    assert len(generated.headers["x-request-id"]) == 32


def test_resolve_trace_id_rejects_garbage():
    assert resolve_trace_id("ok-trace-id-1") == "ok-trace-id-1"
    for bad in (None, "", "short", "has spaces in it!", "x" * 65, "evil\nnewline"):
        assert resolve_trace_id(bad) != bad
