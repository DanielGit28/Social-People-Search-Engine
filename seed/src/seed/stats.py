"""Row counts, degree distribution, and persona sanity checks, read back from Postgres.

The queries live in `seed/sql/*.sql` so they can also be run by hand in psql.
"""

from typing import Any

from psycopg.rows import dict_row

from seed.db import connect
from seed.personas import COLLISIONS, PERSONAS, SPECIALS
from seed.queries import sql


def collect() -> dict[str, Any]:
    handles = [p.handle for p in PERSONAS] + [s.handle for s in SPECIALS]
    with connect() as conn, conn.cursor(row_factory=dict_row) as cur:

        def one(name: str, **params: Any) -> dict[str, Any]:
            row = cur.execute(sql(name), params or None).fetchone()
            assert row is not None, name
            return row

        def many(name: str, **params: Any) -> list[dict[str, Any]]:
            return cur.execute(sql(name), params or None).fetchall()

        counts = one("row_counts")
        degree = one("degree_distribution")
        asymmetric = one("asymmetric_connections")["asymmetric"]
        people = many("people_by_handle", handles=handles)
        collisions = {
            r["name"]: r["users"] for r in many("name_collisions", names=list(COLLISIONS))
        }
    return {
        "counts": counts,
        "degree": degree,
        "private_pct": float(degree.pop("private_pct")),
        "asymmetric_connection_rows": asymmetric,
        "people": people,
        "collisions": collisions,
        "missing_people": sorted(set(handles) - {p["handle"] for p in people}),
    }


def render(s: dict[str, Any]) -> str:
    lines = ["", "== Row counts"]
    lines += [f"  {k:<12} {v:>10,}" for k, v in s["counts"].items()]
    d = s["degree"]
    lines += [
        "",
        "== Degree distribution (connections per user)",
        f"  min {d['min']}  p50 {d['p50']}  p90 {d['p90']}  p99 {d['p99']}  max {d['max']}"
        f"  mean {d['mean']}  users>1500: {d['over_1500']}",
        f"  private profiles: {s['private_pct']}%   asymmetric rows: "
        f"{s['asymmetric_connection_rows']}",
        "",
        "== Name collisions",
    ]
    lines += [f"  {k:<16} {v}" for k, v in s["collisions"].items()]
    lines += ["", "== Personas and special people"]
    lines += [
        f"  {p['handle']:<26} {p['name']:<18} {p['company']:<17} {p['city']:<10} "
        f"{p['connections']:>5} conns"
        for p in s["people"]
    ]
    if s["missing_people"]:
        lines.append(f"  MISSING: {', '.join(s['missing_people'])}")
    return "\n".join(lines)
