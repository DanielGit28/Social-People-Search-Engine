"""CLI: python -m seed {generate,load,stats,all} ..."""

import argparse
import sys
import time
from pathlib import Path

from core import demo
from core.config import get_settings
from core.logs import configure_logging, get_logger

log = get_logger("seed")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m seed")
    sub = parser.add_subparsers(dest="cmd", required=True)
    gen = sub.add_parser("generate", help="write deterministic CSVs")
    gen.add_argument("--users", type=int, default=20_000)
    gen.add_argument("--seed", type=int, default=42)
    gen.add_argument("--out", type=Path, default=Path("data"))
    ld = sub.add_parser("load", help="COPY CSVs into Postgres (truncates first)")
    ld.add_argument("--data", type=Path, default=Path("data"))
    sub.add_parser("stats", help="print counts, degree distribution, personas")
    bi = sub.add_parser("bootstrap-index", help="bulk-load OpenSearch from Postgres (backfill)")
    bi.add_argument("--keep", action="store_true", help="don't recreate the index first")
    br = sub.add_parser("bootstrap-redis", help="load conn:/blk:/feat: sets from Postgres")
    br.add_argument("--keep", action="store_true", help="don't FLUSHDB first")
    bp = sub.add_parser("bootstrap-pymk", help="precompute PYMK (default: the demo personas)")
    bp.add_argument("--handles", nargs="+", help="users to precompute instead of the personas")
    al = sub.add_parser("all", help="generate + load + bootstrap index/redis/pymk + stats")
    al.add_argument("--users", type=int, default=20_000)
    al.add_argument("--seed", type=int, default=42)
    al.add_argument("--out", type=Path, default=Path("data"))
    args = parser.parse_args(argv)

    settings = get_settings()
    json = None if settings.log_format == "auto" else settings.log_format == "json"
    configure_logging("seed", settings.env, settings.log_level, json=json)

    # Imports deferred so `--help` stays instant.
    from seed import bootstrap, generate, load, stats

    start = time.perf_counter()
    if args.cmd in ("generate", "all"):
        t = time.perf_counter()
        ds = generate.generate(args.users, args.seed)
        counts = generate.write_csv(ds, args.out)
        log.info("seed.generated", seconds=round(time.perf_counter() - t, 1), **counts)
    if args.cmd in ("load", "all"):
        data_dir = args.data if args.cmd == "load" else args.out
        t = time.perf_counter()
        timings = load.load(data_dir)
        log.info("seed.loaded", seconds=round(time.perf_counter() - t, 1), **timings)
    if args.cmd in ("bootstrap-index", "all"):
        bootstrap.bootstrap_index(recreate=not getattr(args, "keep", False))
    if args.cmd in ("bootstrap-redis", "all"):
        bootstrap.bootstrap_redis(flush=not getattr(args, "keep", False))
    if args.cmd in ("bootstrap-pymk", "all"):
        handles = getattr(args, "handles", None) or [h for h, _ in demo.PERSONAS]
        bootstrap.bootstrap_pymk(handles)
    if args.cmd in ("stats", "all"):
        report = stats.collect()
        print(stats.render(report), flush=True)
        if report["missing_people"] or report["asymmetric_connection_rows"]:
            log.error("seed.stats_failed", missing=report["missing_people"])
            return 1
    log.info("seed.done", cmd=args.cmd, seconds=round(time.perf_counter() - start, 1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
