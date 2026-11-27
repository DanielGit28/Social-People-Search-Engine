"""Row counts, degree distribution, and persona sanity checks, read back from Postgres."""

from typing import Any

from seed.db import connect
from seed.personas import PERSONAS, SPECIALS


def collect() -> dict[str, Any]:
    with connect() as conn, conn.cursor() as cur:
        counts = {}
        for t in ("cities", "companies", "schools", "users", "connections", "blocks", "outbox"):
            cur.execute(f"SELECT count(*) FROM {t}")
            counts[t] = cur.fetchone()[0]  # type: ignore[index]
        cur.execute(
            """
            SELECT min(connection_count),
                   percentile_disc(0.5) WITHIN GROUP (ORDER BY connection_count),
                   percentile_disc(0.9) WITHIN GROUP (ORDER BY connection_count),
                   percentile_disc(0.99) WITHIN GROUP (ORDER BY connection_count),
                   max(connection_count),
                   round(avg(connection_count), 1),
                   count(*) FILTER (WHERE connection_count > 1500),
                   round(100.0 * avg(is_private::int), 2)
            FROM users
            """
        )
        row = cur.fetchone()
        assert row is not None
        degree = dict(zip(["min", "p50", "p90", "p99", "max", "mean", "over_1500"], row[:7],
                          strict=True))  # fmt: skip
        cur.execute(
            "SELECT count(*) FROM connections c "
            "WHERE NOT EXISTS (SELECT 1 FROM connections r "
            "WHERE r.user_id = c.other_id AND r.other_id = c.user_id)"
        )
        asymmetric = cur.fetchone()[0]  # type: ignore[index]
        handles = [p.handle for p in PERSONAS] + [s.handle for s in SPECIALS]
        cur.execute(
            "SELECT u.handle, u.full_name, co.name, ci.name, u.connection_count "
            "FROM users u JOIN companies co ON co.id = u.company_id "
            "JOIN cities ci ON ci.id = u.city_id WHERE u.handle = ANY(%s) ORDER BY u.id",
            (handles,),
        )
        people = [dict(zip(["handle", "name", "company", "city", "connections"], r, strict=True))
                  for r in cur.fetchall()]  # fmt: skip
        cur.execute(
            "SELECT full_name, count(*) FROM users "
            "WHERE full_name IN ('María Rodríguez', 'José Fernández', 'Daniel Mora', 'Ana Solís') "
            "GROUP BY full_name ORDER BY 2 DESC"
        )
        collisions: dict[str, int] = dict(cur.fetchall())
    return {
        "counts": counts,
        "degree": degree,
        "private_pct": float(row[7]),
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
