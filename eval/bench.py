"""Quick local latency check (P3 'done when'). The full load test is k6 in P8.

Replays realistic typing: prefixes of real names ("ma", "mar", "mari", ...) from many
viewers, 70% typeahead / 30% search, with N concurrent clients. Reports server-side
(`timings.total_ms`, debug=1) and client-side percentiles, overall and cache-misses only.
"""

import argparse
import asyncio
import os
import random
import time
from typing import Any

import httpx
import psycopg

API = os.environ.get("API_URL", "http://localhost:8000")
DB = os.environ.get("EVAL_DATABASE_URL", "postgresql://people:people@localhost:5432/people")


def pct(values: list[float], p: float) -> float:
    if not values:
        return float("nan")
    values = sorted(values)
    return values[min(len(values) - 1, round(p / 100 * (len(values) - 1)))]


def workload(n: int, seed: int) -> list[tuple[str, int, str]]:
    rng = random.Random(seed)
    with psycopg.connect(DB) as conn:
        names = [
            r[0]
            for r in conn.execute("SELECT full_name FROM users ORDER BY md5(id::text) LIMIT 400")
        ]
        titles = [r[0] for r in conn.execute("SELECT DISTINCT title FROM users LIMIT 60")]
        viewers = [
            r[0] for r in conn.execute("SELECT id FROM users ORDER BY md5(id::text) LIMIT 300")
        ]
    viewers += [1, 2, 3, 4, 5] * 20  # personas are popular in the demo
    reqs: list[tuple[str, int, str]] = []
    while len(reqs) < n:
        viewer = rng.choice(viewers)
        if rng.random() < 0.7:
            name = rng.choice(names)
            for end in range(2, min(len(name), 14) + 1):  # one typing session
                reqs.append(("typeahead", viewer, name[:end]))
        else:
            reqs.append(("search", viewer, rng.choice(titles + names)))
    return reqs[:n]


async def run(n: int, concurrency: int, seed: int) -> None:
    reqs = workload(n, seed)
    results: dict[str, list[tuple[float, float, bool]]] = {"typeahead": [], "search": []}
    errors = 0
    queue: asyncio.Queue[tuple[str, int, str]] = asyncio.Queue()
    for r in reqs:
        queue.put_nowait(r)

    async def worker(client: httpx.AsyncClient) -> None:
        nonlocal errors
        while not queue.empty():
            endpoint, viewer, q = queue.get_nowait()
            t = time.perf_counter()
            resp = await client.get(
                f"/v1/{endpoint}", params={"q": q, "debug": 1}, headers={"X-Viewer-Id": str(viewer)}
            )
            client_ms = (time.perf_counter() - t) * 1000
            if resp.status_code != 200:
                errors += 1
                continue
            body: dict[str, Any] = resp.json()
            results[endpoint].append((body["timings"]["total_ms"], client_ms, body["cache_hit"]))

    limits = httpx.Limits(max_connections=concurrency)
    start = time.perf_counter()
    async with httpx.AsyncClient(base_url=API, timeout=10, limits=limits) as client:
        await asyncio.gather(*(worker(client) for _ in range(concurrency)))
    elapsed = time.perf_counter() - start

    total = sum(len(v) for v in results.values())
    print(
        f"{total} requests in {elapsed:.1f}s ({total / elapsed:.0f} req/s), "
        f"concurrency {concurrency}, errors {errors}"
    )
    slo = {"typeahead": 100.0, "search": 200.0}
    for endpoint, rows in results.items():
        if not rows:
            continue
        server = [r[0] for r in rows]
        client_lat = [r[1] for r in rows]
        misses = [r[0] for r in rows if not r[2]]
        hit_ratio = 1 - len(misses) / len(rows)
        p95 = pct(server, 95)
        verdict = "PASS" if p95 < slo[endpoint] else "FAIL"
        print(
            f"  {endpoint:<9} n={len(rows):<5} cache-hit {hit_ratio:5.1%} | server p50 "
            f"{pct(server, 50):6.1f} p95 {p95:6.1f} p99 {pct(server, 99):6.1f} ms | "
            f"misses p95 {pct(misses, 95):6.1f} | client p95 {pct(client_lat, 95):6.1f} ms | "
            f"SLO p95<{slo[endpoint]:.0f} {verdict}"
        )


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("-n", type=int, default=3000)
    ap.add_argument("-c", "--concurrency", type=int, default=16)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    asyncio.run(run(a.n, a.concurrency, a.seed))
