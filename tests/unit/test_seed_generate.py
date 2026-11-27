import hashlib
from collections import Counter

import pytest

from seed.generate import ascii_slug, generate, write_csv
from seed.personas import COLLISIONS, PERSONAS, SPECIALS

N = 4000


@pytest.fixture(scope="module")
def ds():
    return generate(N, seed=42)


def _digest(path) -> dict[str, str]:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(path.iterdir())}


def test_same_seed_gives_identical_csvs(tmp_path):
    write_csv(generate(N, seed=7), tmp_path / "a")
    write_csv(generate(N, seed=7), tmp_path / "b")
    assert _digest(tmp_path / "a") == _digest(tmp_path / "b")


def test_different_seed_differs(tmp_path):
    write_csv(generate(N, seed=1), tmp_path / "a")
    write_csv(generate(N, seed=2), tmp_path / "b")
    assert _digest(tmp_path / "a")["users.csv"] != _digest(tmp_path / "b")["users.csv"]


def test_rejects_tiny_datasets():
    with pytest.raises(ValueError):
        generate(100)


def test_graph_invariants(ds):
    ids = {u.id for u in ds.users}
    assert all(a < b for a, b in ds.edges), "edges stored as (low, high), no self-edges"
    assert all(a in ids and b in ids for a, b in ds.edges)
    deg = ds.degrees()
    regular = [u.id for u in ds.users if u.id not in ds.personas.values()]
    assert min(deg.get(u, 0) for u in regular) >= 3


def test_blocks_are_valid_and_disjoint_from_connections(ds):
    assert len(ds.blocks) == len(set(ds.blocks))
    for a, b in ds.blocks:
        assert a != b
        assert (min(a, b), max(a, b)) not in ds.edges
        assert (b, a) not in ds.blocks


def test_handles_unique_and_ascii(ds):
    handles = [u.handle for u in ds.users]
    assert len(handles) == len(set(handles))
    assert all(h.isascii() for h in handles)


def test_private_rate_roughly_five_percent(ds):
    rate = sum(u.is_private for u in ds.users) / len(ds.users)
    assert 0.03 < rate < 0.07


def test_collisions(ds):
    names = Counter(u.full_name for u in ds.users)
    for name, count in COLLISIONS.items():
        assert names[name] == count, name


def test_personas_exist_with_expected_neighborhoods(ds):
    deg = ds.degrees()
    assert set(ds.personas) == {p.handle for p in PERSONAS}
    assert set(ds.specials) == {s.handle for s in SPECIALS}
    assert deg.get(ds.personas["newbie"], 0) == 0
    assert deg[ds.personas["marco.founder"]] > 1000
    for p in PERSONAS:
        if p.friends.total and p.handle != "marco.founder":  # marco is pool-limited at small N
            # within a few of the spec (special people's friend_of adds edges)
            assert deg[ds.personas[p.handle]] >= p.friends.total * 0.9, p.handle


def _adj(ds) -> dict[int, set[int]]:
    adj: dict[int, set[int]] = {}
    for a, b in ds.edges:
        adj.setdefault(a, set()).add(b)
        adj.setdefault(b, set()).add(a)
    return adj


def test_designated_people_are_wired(ds):
    adj = _adj(ds)
    pid, sid = ds.personas, ds.specials
    for s in SPECIALS:
        for persona in s.friend_of:
            assert pid[persona] in adj[sid[s.handle]]
        for persona, k in s.mutuals_with.items():
            mutuals = adj[sid[s.handle]] & adj[pid[persona]]
            assert len(mutuals) >= k, (s.handle, persona)


def test_persona_friends_have_no_competing_marias(ds):
    """Only designated people may be 1st-degree Mari* connections of personas."""
    adj = _adj(ds)
    by_id = {u.id: u for u in ds.users}
    designated = set(ds.specials.values())
    for handle, pid in ds.personas.items():
        for friend in adj.get(pid, ()):
            if friend in designated:
                continue
            assert not ascii_slug(by_id[friend].full_name).startswith("mari"), handle


def test_ascii_slug():
    assert ascii_slug("María José Rodríguez") == "maria.jose.rodriguez"
    assert ascii_slug("  Ñandú  O'Brien ") == "nandu.o.brien"
