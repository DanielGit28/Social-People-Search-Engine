from fastapi.testclient import TestClient

from api.main import create_app
from core.config import Settings
from tests.unit.test_api_ops import FakeClients


class FakePipe:
    def __init__(self, store: dict[str, int]) -> None:
        self.store: dict[str, int] = store
        self.ops: list[str] = []

    def incr(self, key):
        self.ops.append(key)

    def expire(self, *a, **k):
        pass

    async def execute(self):
        key = self.ops[0]
        self.store[key] = self.store.get(key, 0) + 1
        return [self.store[key], True]


class FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, int] = {}

    def pipeline(self, transaction: bool = False) -> FakePipe:
        return FakePipe(self.store)


def test_rate_limit_returns_problem_429_after_limit():
    clients = FakeClients()
    clients.redis = FakeRedis()  # type: ignore[attr-defined]
    app = create_app(Settings(env="test", rate_limit_per_min=3), clients=clients)  # type: ignore[arg-type]
    with TestClient(app) as c:
        codes = [c.get("/v1/nope").status_code for _ in range(5)]
        assert codes[:3] == [404, 404, 404] and codes[3:] == [429, 429]
        r = c.get("/v1/nope")
        assert r.headers["content-type"] == "application/problem+json"
        assert int(r.headers["retry-after"]) <= 60
        assert c.get("/health").status_code == 200  # ops endpoints are never limited
