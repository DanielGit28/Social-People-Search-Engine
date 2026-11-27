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
