"""Runs against the local compose stack: `make up`, then `make test-integration`."""

import os

import httpx
import pytest

API = os.environ.get("API_URL", "http://localhost:8000")


@pytest.mark.integration
def test_ready_all_green():
    r = httpx.get(f"{API}/ready", timeout=10)
    assert r.status_code == 200, r.text
    assert set(r.json()["checks"].values()) == {"ok"}, r.json()
