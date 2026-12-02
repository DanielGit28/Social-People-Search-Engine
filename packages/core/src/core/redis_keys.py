"""Redis/Valkey key names (PLAN.md Section 9). One place, so names never drift."""


def conn(user_id: int) -> str:
    return f"conn:{user_id}"


def blk(user_id: int) -> str:
    return f"blk:{user_id}"


def feat(user_id: int) -> str:
    return f"feat:{user_id}"


def ver(user_id: int) -> str:
    return f"ver:{user_id}"


# Bumped by the indexer whenever documents change; part of every search/typeahead cache key.
INDEX_GEN = "gen:index"
PYMK_STALE = "pymk:stale"
EVENTS_RECENT = "events:recent"
EVENTS_RECENT_MAX = 50


# --- PYMK (PLAN.md Section 8): ranked ids (ZSET) + per-id details and "_at" stamp (HASH)
PYMK_TTL_S = 24 * 3600


def pymk(user_id: int) -> str:
    return f"pymk:{user_id}"


def pymk_details(user_id: int) -> str:
    return f"pymk:r:{user_id}"


# --- Search signals: daily click ZSETs rolled into pop:7d by the signals-worker
POP_7D = "pop:7d"
CLICKS_TTL_S = 8 * 24 * 3600


def clicks_day(yyyymmdd: str) -> str:
    return f"clicks:d:{yyyymmdd}"


def signal_seen(event_id: str) -> str:
    """Dedupe marker: a replayed click event is counted once (TTL = CLICKS_TTL_S)."""
    return f"sig:seen:{event_id}"
