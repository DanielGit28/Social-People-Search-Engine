"""CSV → Postgres with COPY (fast path; bypasses the outbox on purpose: this is the backfill)."""

import time
from pathlib import Path

from core.logs import get_logger
from seed.db import connect

log = get_logger(__name__)

# Load order respects foreign keys.
TABLES: tuple[tuple[str, str], ...] = (
    ("cities", "id, name, country, lat, lon"),
    ("companies", "id, name, industry, size_bucket"),
    ("schools", "id, name, city_id"),
    ("users", "id, handle, full_name, headline, title, company_id, school_id, city_id, bio, "
              "is_private, connection_count, version, created_at, updated_at"),
    ("connections", "user_id, other_id, created_at"),
    ("blocks", "blocker_id, blocked_id, created_at"),
)  # fmt: skip

COPY_CHUNK = 1 << 20


def load(data_dir: Path) -> dict[str, float]:
    timings: dict[str, float] = {}
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "TRUNCATE outbox, blocks, connections, users, schools, companies, cities "
            "RESTART IDENTITY CASCADE"
        )
        for table, columns in TABLES:
            start = time.perf_counter()
            sql = f"COPY {table} ({columns}) FROM STDIN WITH (FORMAT csv, HEADER true)"
            with (data_dir / f"{table}.csv").open("rb") as f, cur.copy(sql) as copy:
                while chunk := f.read(COPY_CHUNK):
                    copy.write(chunk)
            timings[table] = round(time.perf_counter() - start, 2)
            log.info("seed.copied", table=table, rows=cur.rowcount, seconds=timings[table])
        # Explicit ids were inserted; move the identity sequence past them for POST /v1/users.
        cur.execute(
            "SELECT setval(pg_get_serial_sequence('users', 'id'), "
            "(SELECT COALESCE(MAX(id), 1) FROM users))"
        )
        conn.commit()
    with connect() as conn:
        conn.autocommit = True
        start = time.perf_counter()
        conn.execute("ANALYZE")
        timings["analyze"] = round(time.perf_counter() - start, 2)
    return timings
