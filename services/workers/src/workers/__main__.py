"""python -m workers WORKER [--group G] [--exit-when-idle S]

WORKER: outbox-relay | indexer | graph-worker | signals-worker
"""

import argparse
import sys

from core.config import get_settings
from core.logs import configure_logging


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m workers")
    parser.add_argument(
        "worker", choices=["outbox-relay", "indexer", "graph-worker", "signals-worker"]
    )
    parser.add_argument("--group", help="consumer group id (default: the worker name)")
    parser.add_argument(
        "--exit-when-idle",
        type=float,
        metavar="SECONDS",
        help="stop after SECONDS with no messages (replays / tests)",
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    json = None if settings.log_format == "auto" else settings.log_format == "json"
    configure_logging(args.worker, settings.env, settings.log_level, json=json)

    if args.worker == "outbox-relay":
        from workers import outbox_relay

        outbox_relay.run(settings)
        return 0

    kwargs = {"group_id": args.group, "exit_when_idle_s": args.exit_when_idle}
    if args.worker == "indexer":
        from workers import indexer

        indexer.build(settings, **kwargs).run()
    elif args.worker == "signals-worker":
        from workers import signals_worker

        signals_worker.build(settings, **kwargs).run()
    else:
        from workers import graph_worker

        graph_worker.build(settings, **kwargs).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
