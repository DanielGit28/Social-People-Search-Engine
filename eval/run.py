"""Golden relevance + privacy eval against the running API (`make eval`).

Checks eval/golden.yaml cases, the distinct-top-1 property, and privacy rules sampled from
the database. Writes eval/out/report.json; exits non-zero on any failure.
"""

import json
import os
import sys
from pathlib import Path
from typing import Any

import httpx
import psycopg
import yaml

API = os.environ.get("API_URL", "http://localhost:8000")
DB = os.environ.get("EVAL_DATABASE_URL", "postgresql://people:people@localhost:5432/people")
ROOT = Path(__file__).parent


MODES = ("keyword", "hybrid")


def call(
    endpoint: str, viewer: int | None, q: str, limit: int = 20, mode: str | None = None
) -> list[dict[str, Any]]:
    headers = {"X-Viewer-Id": str(viewer)} if viewer else {}
    params: dict[str, Any] = {"q": q, "limit": limit}
    if mode:
        params["mode"] = mode
    r = httpx.get(f"{API}/v1/{endpoint}", params=params, headers=headers, timeout=10)
    r.raise_for_status()
    items: list[dict[str, Any]] = r.json()["items"]
    return items


def all_search_ids(viewer: int, q: str, mode: str = "keyword") -> set[int]:
    """Every id the viewer can reach for q (walks all pages, max 200)."""
    ids: set[int] = set()
    cursor = None
    while True:
        params: dict[str, Any] = {"q": q, "limit": 50, "mode": mode}
        if cursor:
            params["cursor"] = cursor
        r = httpx.get(
            f"{API}/v1/search", params=params, headers={"X-Viewer-Id": str(viewer)}, timeout=10
        )
        r.raise_for_status()
        body = r.json()
        ids |= {i["id"] for i in body["items"]}
        cursor = body["next_cursor"]
        if not cursor:
            return ids


def main() -> int:
    golden = yaml.safe_load((ROOT / "golden.yaml").read_text(encoding="utf-8"))
    personas = {p["handle"]: p["id"] for p in httpx.get(f"{API}/v1/demo/personas").json()}
    results: list[dict[str, Any]] = []

    def record(name: str, ok: bool, detail: str) -> None:
        results.append({"check": name, "ok": ok, "detail": detail})
        print(f"  {'PASS' if ok else 'FAIL'}  {name:<58} {detail}")

    print("== Golden cases")
    for case in golden["cases"]:
        viewer = personas[case["viewer"]]
        items = call(case["endpoint"], viewer, case["query"], mode=case.get("mode"))
        top = items[0]["handle"] if items else None
        ok = top == case["expect_top1"] and top not in case.get("expect_not_top1", [])
        mode = f" ({case['mode']})" if case.get("mode") else ""
        name = f"{case['viewer']} {case['endpoint']} {case['query']!r}{mode}"
        reasons = items[0]["reasons"] if items else []
        record(name, ok, f"top1={top} (want {case['expect_top1']}) {reasons}")

    print("== Distinct top-1")
    for spec in golden["distinct_top1"]:
        tops = {
            v: (call("typeahead", personas[v], spec["query"]) or [{}])[0].get("handle")
            for v in spec["viewers"]
        }
        ok = len(set(tops.values())) == len(tops) and None not in tops.values()
        record(f"distinct top-1 for {spec['query']!r}", ok, json.dumps(tops))

    print("== Semantic (mode=hybrid, S1)")
    for case in golden.get("semantic", []):
        items = call("search", personas[case["viewer"]], case["query"], mode="hybrid")
        top = items[: case["top"]]
        want_city, want_title = case["expect"]["city"], case["expect"]["title_contains"].lower()
        misses = [
            f"{i['title']} @ {i['city']}"
            for i in top
            if i["city"] != want_city or want_title not in (i["title"] or "").lower()
        ]
        precision = (len(top) - len(misses)) / case["top"]
        ok = precision >= case.get("min_precision", 1.0)
        name = f"{case['viewer']} hybrid {case['query']!r} P@{case['top']}"
        record(name, ok, f"P@{case['top']}={precision:.2f} misses={misses}")

    if os.environ.get("EVAL_SKIP_DB"):  # e.g. against the cloud API: RDS isn't reachable
        print("== Privacy: skipped (EVAL_SKIP_DB)")
        return report(results)
    print("== Privacy (sampled from the database; hidden-checks run in every search mode)")
    with psycopg.connect(DB) as conn:
        private = conn.execute(
            """
            SELECT DISTINCT ON (p.id) p.id, p.full_name, c.other_id AS friend, s.id AS stranger
            FROM users p
            JOIN connections c ON c.user_id = p.id
            CROSS JOIN LATERAL (
                SELECT u.id FROM users u
                WHERE u.id <> p.id AND u.city_id = p.city_id
                  AND NOT EXISTS (SELECT 1 FROM connections x
                                  WHERE x.user_id = u.id AND x.other_id = p.id)
                  AND NOT EXISTS (SELECT 1 FROM blocks b
                                  WHERE (b.blocker_id = u.id AND b.blocked_id = p.id)
                                     OR (b.blocker_id = p.id AND b.blocked_id = u.id))
                LIMIT 1) s
            WHERE p.is_private
            ORDER BY p.id LIMIT 5
            """
        ).fetchall()
        blocks = conn.execute(
            """
            SELECT b.blocker_id, b.blocked_id,
                   x.full_name AS blocker_name, y.full_name AS blocked_name
            FROM blocks b JOIN users x ON x.id = b.blocker_id JOIN users y ON y.id = b.blocked_id
            WHERE NOT x.is_private AND NOT y.is_private
            ORDER BY b.blocker_id LIMIT 5
            """
        ).fetchall()
    for pid, name, friend, stranger in private:
        record(
            f"private {pid} visible to 1st-degree {friend}",
            pid in all_search_ids(friend, name),
            name,
        )
        for mode in MODES:
            record(
                f"private {pid} hidden from stranger {stranger} ({mode})",
                pid not in all_search_ids(stranger, name, mode),
                name,
            )
    for blocker, blocked, blocker_name, blocked_name in blocks:
        for mode in MODES:
            record(
                f"blocked {blocked} hidden from blocker {blocker} ({mode})",
                blocked not in all_search_ids(blocker, blocked_name, mode),
                blocked_name,
            )
            record(
                f"blocker {blocker} hidden from blocked {blocked} ({mode})",
                blocker not in all_search_ids(blocked, blocker_name, mode),
                blocker_name,
            )

    return report(results)


def report(results: list[dict[str, Any]]) -> int:
    out = ROOT / "out"
    out.mkdir(exist_ok=True)
    (out / "report.json").write_text(
        json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    failed = [r for r in results if not r["ok"]]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
