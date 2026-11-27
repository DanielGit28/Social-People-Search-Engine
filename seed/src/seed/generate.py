"""Deterministic synthetic dataset: same `--seed` and `--users` → byte-identical CSVs.

Shape (PLAN.md Section 12):
- ~40 cities, ~2,000 companies (power-law sizes), ~150 schools; all names fictional.
- Users with locale-appropriate names, templated titles/headlines/bios, 5% private.
- Power-law degree graph: edges 55% same company, 25% same school, 12% same city, 8% random.
- ~0.5% of users block someone (never a connection).
- Personas + special people (seed.personas) wired in after the random graph.
"""

import csv
import json
import math
import random
import re
import unicodedata
from bisect import bisect
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from itertools import accumulate
from pathlib import Path
from typing import Any

from faker import Faker

from core.logs import get_logger
from seed import reference as ref
from seed.personas import (
    COLLISIONS,
    FIXED_COMPANIES,
    FIXED_SCHOOLS,
    PERSONAS,
    SPECIALS,
    FriendMix,
)

log = get_logger(__name__)

EPOCH = datetime(2021, 1, 1, tzinfo=UTC)
SNAPSHOT = datetime(2026, 11, 1, tzinfo=UTC)  # fixed "now" so output never depends on the clock
N_COMPANIES = 2000
N_SCHOOLS = 150
PRIVATE_RATE = 0.05
BLOCK_RATE = 0.005
EDGE_MIX = (("company", 0.55), ("school", 0.25), ("city", 0.12), ("random", 0.08))
DEGREE_MEDIAN = 15
DEGREE_SIGMA = 0.8
MIN_DEGREE = 3
N_HUBS = 8


# ---------------------------------------------------------------- data classes


@dataclass
class City:
    id: int
    name: str
    country: str
    lat: float
    lon: float
    spec: ref.CitySpec


@dataclass
class Company:
    id: int
    name: str
    industry: str
    size_bucket: str
    city_id: int
    weight: float


@dataclass
class School:
    id: int
    name: str
    city_id: int


@dataclass
class User:
    id: int
    handle: str
    full_name: str
    headline: str
    title: str
    company_id: int
    school_id: int
    city_id: int
    bio: str
    is_private: bool
    created_at: datetime


@dataclass
class Dataset:
    seed: int
    cities: list[City]
    companies: list[Company]
    schools: list[School]
    users: list[User]
    edges: set[tuple[int, int]]  # undirected, (low, high)
    blocks: list[tuple[int, int]]  # (blocker, blocked)
    personas: dict[str, int] = field(default_factory=dict)  # handle -> id
    specials: dict[str, int] = field(default_factory=dict)

    def degrees(self) -> dict[int, int]:
        deg: dict[int, int] = defaultdict(int)
        for a, b in self.edges:
            deg[a] += 1
            deg[b] += 1
        return deg


# ---------------------------------------------------------------- helpers


class Weighted[T]:
    """O(log n) weighted sampling with a fixed rng."""

    def __init__(self, items: list[T], weights: list[float]) -> None:
        self.items = items
        self.cum = list(accumulate(weights))

    def pick(self, rng: random.Random) -> T:
        return self.items[bisect(self.cum, rng.random() * self.cum[-1])]


def ascii_slug(text: str) -> str:
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", ".", folded.lower()).strip(".")


def size_bucket(expected_employees: float) -> str:
    for limit, label in ((10, "1-10"), (50, "11-50"), (200, "51-200"), (1000, "201-1000")):
        if expected_employees <= limit:
            return label
    return "1000+"


class Names:
    """Locale-aware full names. Spanish-speaking locales get 1 or 2 surnames."""

    def __init__(self, seed: int) -> None:
        self.fakers: dict[str, Faker] = {}
        for i, loc in enumerate(("es_MX", "es_CO", "es_AR", "es_CL", "es_ES", "pt_BR", "pt_PT",
                                 "en_US")):  # fmt: skip
            f = Faker(loc)
            f.seed_instance(seed * 1000 + i)
            self.fakers[loc] = f

    def full_name(self, locale: str, rng: random.Random) -> str:
        female = rng.random() < 0.5
        fk = self.fakers["es_MX" if locale == "cr" else locale]
        first = fk.first_name_female() if female else fk.first_name_male()
        if locale == "cr":
            surnames = [rng.choice(ref.CR_SURNAMES) for _ in range(1 if rng.random() < 0.7 else 2)]
            return f"{first} {' '.join(surnames)}"
        if locale.startswith("es") and rng.random() < 0.3:
            return f"{first} {fk.last_name()} {fk.last_name()}"
        return f"{first} {fk.last_name()}"


class Handles:
    def __init__(self) -> None:
        self.taken: set[str] = set()

    def claim(self, wanted: str) -> str:
        if wanted in self.taken:
            raise ValueError(f"handle already taken: {wanted}")
        self.taken.add(wanted)
        return wanted

    def make(self, full_name: str) -> str:
        base = ascii_slug(full_name) or "user"
        handle, n = base, 1
        while handle in self.taken:
            n += 1
            handle = f"{base}{n}"
        self.taken.add(handle)
        return handle


# ---------------------------------------------------------------- reference data


def build_cities() -> list[City]:
    return [City(i + 1, c.name, c.country, c.lat, c.lon, c) for i, c in enumerate(ref.CITIES)]


def _zipf(rank: int) -> float:
    return 1.0 / (rank**1.1)


def build_companies(rng: random.Random, cities: list[City], n_users: int) -> list[Company]:
    city_by_name = {c.name: c for c in cities}
    city_picker = Weighted(cities, [c.spec.weight for c in cities])
    names: list[str] = []
    seen = {name for name, *_ in FIXED_COMPANIES}
    while len(names) < N_COMPANIES - len(FIXED_COMPANIES):
        if rng.random() < 0.5:
            root = rng.choice(ref.COMPANY_ROOTS)
        else:
            root = "".join(rng.choice(ref.SYLLABLES) for _ in range(rng.choice((2, 3)))).title()
        name = f"{root} {rng.choice(ref.COMPANY_SUFFIXES)}"
        if name not in seen:
            seen.add(name)
            names.append(name)

    # Ranks 1..N for random companies, with fixed companies spliced in at their rank.
    fixed_by_rank = {rank: (name, ind, city) for name, ind, city, rank in FIXED_COMPANIES}
    total_weight = sum(_zipf(r) for r in range(1, N_COMPANIES + 1))
    companies: list[Company] = []
    it = iter(names)
    for rank in range(1, N_COMPANIES + 1):
        weight = _zipf(rank)
        expected = n_users * weight / total_weight
        if rank in fixed_by_rank:
            name, industry, city_name = fixed_by_rank[rank]
            city_id = city_by_name[city_name].id
        else:
            name, industry, city_id = next(it), rng.choice(ref.INDUSTRIES), city_picker.pick(rng).id
        companies.append(Company(rank, name, industry, size_bucket(expected), city_id, weight))
    return companies


def build_schools(rng: random.Random, cities: list[City]) -> list[School]:
    city_by_name = {c.name: c for c in cities}
    city_picker = Weighted(cities, [c.spec.weight for c in cities])
    schools = [
        School(i + 1, name, city_by_name[city].id) for i, (name, city) in enumerate(FIXED_SCHOOLS)
    ]
    seen = {s.name for s in schools}
    while len(schools) < N_SCHOOLS:
        city = city_picker.pick(rng)
        if city.country in ("United States", "Canada"):
            templates = ref.SCHOOL_TEMPLATES_EN
        elif city.country in ("Brazil", "Portugal"):
            templates = ref.SCHOOL_TEMPLATES_PT
        else:
            templates = ref.SCHOOL_TEMPLATES_ES
        name = rng.choice(templates).format(root=rng.choice(ref.SCHOOL_ROOTS), city=city.name)
        if name not in seen:
            seen.add(name)
            schools.append(School(len(schools) + 1, name, city.id))
    return schools


# ---------------------------------------------------------------- users


class Profiles:
    """Title/headline/bio generation for a given company."""

    def __init__(self, companies: list[Company], cities: list[City]) -> None:
        self.company = {c.id: c for c in companies}
        self.city = {c.id: c for c in cities}
        self.seniority = Weighted([s for s, _ in ref.SENIORITY], [w for _, w in ref.SENIORITY])

    def family_for(self, title: str) -> str:
        for fam, rf in ref.ROLE_FAMILIES.items():
            if any(t in title for t in rf.titles):
                return fam
        return "business"

    def random_title(self, company_id: int, rng: random.Random) -> str:
        fams = ref.INDUSTRY_FAMILIES[self.company[company_id].industry]
        fam = Weighted(list(fams), list(fams.values())).pick(rng)
        return self.seniority.pick(rng) + rng.choice(ref.ROLE_FAMILIES[fam].titles)

    def texts(
        self, title: str, company_id: int, city_id: int, rng: random.Random
    ) -> tuple[str, str]:
        skills = rng.sample(ref.ROLE_FAMILIES[self.family_for(title)].skills, 3)
        fill = {
            "title": title,
            "company": self.company[company_id].name,
            "city": self.city[city_id].name,
            "skill1": skills[0],
            "skill2": skills[1],
            "skill3": skills[2],
        }
        headline = rng.choice(ref.HEADLINE_TEMPLATES).format(**fill)
        bio = rng.choice(ref.BIO_TEMPLATES).format(**fill)
        return headline, bio


def _created_at(rng: random.Random) -> datetime:
    span = (SNAPSHOT - EPOCH).total_seconds()
    return EPOCH + timedelta(seconds=int(rng.random() * span * 0.95))


def build_users(
    rng: random.Random,
    n_users: int,
    cities: list[City],
    companies: list[Company],
    schools: list[School],
    names: Names,
) -> tuple[list[User], dict[str, int], dict[str, int]]:
    city_by_name = {c.name: c for c in cities}
    company_by_name = {c.name: c for c in companies}
    school_by_name = {s.name: s for s in schools}
    profiles = Profiles(companies, cities)
    handles = Handles()
    users: list[User] = []

    def add(handle: str, full_name: str, title: str, company: str, school: str, city: str) -> int:
        cid, coid = city_by_name[city].id, company_by_name[company].id
        headline, bio = profiles.texts(title, coid, cid, rng)
        uid = len(users) + 1
        users.append(
            User(uid, handles.claim(handle), full_name, headline, title, coid,
                 school_by_name[school].id, cid, bio, False, _created_at(rng))
        )  # fmt: skip
        return uid

    personas = {p.handle: add(p.handle, p.full_name, p.title, p.company, p.school, p.city)
                for p in PERSONAS}  # fmt: skip
    specials = {s.handle: add(s.handle, s.full_name, s.title, s.company, s.school, s.city)
                for s in SPECIALS}  # fmt: skip

    # Regular users.
    city_picker = Weighted(cities, [c.spec.weight for c in cities])
    company_global = Weighted([c.id for c in companies], [c.weight for c in companies])
    companies_by_city: dict[int, list[Company]] = defaultdict(list)
    for c in companies:
        companies_by_city[c.city_id].append(c)
    company_local = {
        cid: Weighted([c.id for c in cs], [c.weight for c in cs])
        for cid, cs in companies_by_city.items()
    }
    schools_by_country: dict[str, list[int]] = defaultdict(list)
    for s in schools:
        schools_by_country[cities[s.city_id - 1].country].append(s.id)
    all_school_ids = [s.id for s in schools]
    locale_pickers = {
        c.id: Weighted([loc for loc, _ in c.spec.locales], [w for _, w in c.spec.locales])
        for c in cities
    }

    for _ in range(n_users - len(users)):
        city = city_picker.pick(rng)
        if city.id in company_local and rng.random() < 0.75:
            company_id = company_local[city.id].pick(rng)
        else:
            company_id = company_global.pick(rng)
        local_schools = schools_by_country.get(city.country)
        if local_schools and rng.random() < 0.8:
            school_id = rng.choice(local_schools)
        else:
            school_id = rng.choice(all_school_ids)
        locale = locale_pickers[city.id].pick(rng)
        full_name = names.full_name(locale, rng)
        while full_name in COLLISIONS:  # collision counts must be exact
            full_name = names.full_name(locale, rng)
        title = profiles.random_title(company_id, rng)
        headline, bio = profiles.texts(title, company_id, city.id, rng)
        users.append(
            User(len(users) + 1, handles.make(full_name), full_name, headline, title, company_id,
                 school_id, city.id, bio, rng.random() < PRIVATE_RATE, _created_at(rng))
        )  # fmt: skip

    # Deliberate name collisions on random regular users (designated specials count).
    reserved = len(personas) + len(specials)
    special_names = [s.full_name for s in SPECIALS]
    candidates = list(range(reserved, len(users)))  # 0-based indexes into `users`
    rng.shuffle(candidates)
    for name, count in COLLISIONS.items():
        for _ in range(count - special_names.count(name)):
            if not candidates:
                break
            u = users[candidates.pop()]
            handles.taken.discard(u.handle)
            u.full_name, u.handle = name, handles.make(name)
            u.headline, u.bio = profiles.texts(u.title, u.company_id, u.city_id, rng)
    return users, personas, specials


# ---------------------------------------------------------------- graph


class Graph:
    def __init__(self) -> None:
        self.edges: set[tuple[int, int]] = set()
        self.adj: dict[int, set[int]] = defaultdict(set)

    def add(self, a: int, b: int) -> bool:
        if a == b:
            return False
        key = (a, b) if a < b else (b, a)
        if key in self.edges:
            return False
        self.edges.add(key)
        self.adj[a].add(b)
        self.adj[b].add(a)
        return True

    def degree(self, u: int) -> int:
        return len(self.adj[u])


def _target_degree(rng: random.Random, cap: int) -> int:
    d = rng.lognormvariate(math.log(DEGREE_MEDIAN), DEGREE_SIGMA)
    return max(MIN_DEGREE, min(cap, round(d)))


def build_graph(
    rng: random.Random, users: list[User], excluded: set[int]
) -> tuple[Graph, dict[str, dict[int, list[int]]]]:
    regular = [u for u in users if u.id not in excluded]
    pools: dict[str, dict[int, list[int]]] = {"company": defaultdict(list),
                                              "school": defaultdict(list),
                                              "city": defaultdict(list)}  # fmt: skip
    for u in regular:
        pools["company"][u.company_id].append(u.id)
        pools["school"][u.school_id].append(u.id)
        pools["city"][u.city_id].append(u.id)
    all_ids = [u.id for u in regular]
    mix = Weighted([k for k, _ in EDGE_MIX], [w for _, w in EDGE_MIX])

    cap = max(50, min(1200, len(regular) // 20))
    targets = {u.id: _target_degree(rng, cap) for u in regular}
    hub_cap = max(cap, min(2500, len(regular) // 10))
    hubs = set(rng.sample(all_ids, min(N_HUBS, len(all_ids))))
    for hub in hubs:
        targets[hub] = rng.randint(min(1500, hub_cap), hub_cap)

    g = Graph()
    order = list(all_ids)
    rng.shuffle(order)
    by_id = {u.id: u for u in regular}
    for uid in order:
        u = by_id[uid]
        keys = {"company": u.company_id, "school": u.school_id, "city": u.city_id}
        # Each user initiates ~half its target; receiving edges supplies the rest.
        # Hubs receive no more than anyone else, so they initiate their whole target.
        initiations = targets[uid] if uid in hubs else (targets[uid] + 1) // 2
        for _ in range(initiations):
            kind = mix.pick(rng)
            pool = all_ids if kind == "random" else pools[kind][keys[kind]]
            if len(pool) < 2:
                pool = pools["city"][u.city_id] if len(pools["city"][u.city_id]) > 1 else all_ids
            for _attempt in range(3):
                if g.add(uid, rng.choice(pool)):
                    break

    # Top up anyone below the minimum degree with same-city partners.
    for u in regular:
        pool = pools["city"][u.city_id] if len(pools["city"][u.city_id]) > MIN_DEGREE else all_ids
        tries = 0
        while g.degree(u.id) < MIN_DEGREE and tries < 50:
            g.add(u.id, rng.choice(pool))
            tries += 1
    return g, pools


def _sample_friends(
    rng: random.Random, pool: list[int], k: int, banned: set[int], g: Graph, uid: int
) -> list[int]:
    candidates = [x for x in pool if x not in banned and x not in g.adj[uid] and x != uid]
    return rng.sample(candidates, min(k, len(candidates)))


def wire_personas(
    rng: random.Random,
    users: list[User],
    g: Graph,
    pools: dict[str, dict[int, list[int]]],
    personas: dict[str, int],
    specials: dict[str, int],
) -> None:
    by_id = {u.id: u for u in users}
    # Persona friends never include specials, collision names, or anyone named Mari*:
    # only the designated people may compete for the `maria` query.
    collision_names = set(COLLISIONS)
    banned = set(personas.values()) | set(specials.values())
    banned |= {
        u.id
        for u in users
        if u.full_name in collision_names or ascii_slug(u.full_name).startswith("mari")
    }
    all_ids = [u.id for u in users if u.id not in banned]

    for p in PERSONAS:
        pid = personas[p.handle]
        u = by_id[pid]
        mix: FriendMix = p.friends
        for kind, k in (("company", mix.company), ("school", mix.school), ("city", mix.city),
                        ("random", mix.random)):  # fmt: skip
            if k == 0:
                continue
            pool = (
                all_ids
                if kind == "random"
                else pools[kind][
                    {"company": u.company_id, "school": u.school_id, "city": u.city_id}[kind]
                ]
            )
            for friend in _sample_friends(rng, pool, k, banned, g, pid):
                g.add(pid, friend)

    for s in SPECIALS:
        sid = specials[s.handle]
        for ph in s.friend_of:
            g.add(sid, personas[ph])
        for ph, k in s.mutuals_with.items():
            persona_friends = sorted(g.adj[personas[ph]] - set(specials.values()))
            for friend in rng.sample(persona_friends, min(k, len(persona_friends))):
                g.add(sid, friend)


def build_blocks(
    rng: random.Random, users: list[User], g: Graph, excluded: set[int]
) -> list[tuple[int, int]]:
    regular = [u for u in users if u.id not in excluded]
    by_city: dict[int, list[int]] = defaultdict(list)
    for u in regular:
        by_city[u.city_id].append(u.id)
    blocks: set[tuple[int, int]] = set()
    target = int(len(regular) * BLOCK_RATE)
    attempts = 0
    while len(blocks) < target and attempts < target * 20:
        attempts += 1
        blocker = rng.choice(regular)
        blocked = rng.choice(by_city[blocker.city_id])
        pair = (blocker.id, blocked)
        if blocked == blocker.id or blocked in g.adj[blocker.id] or pair in blocks:
            continue
        if (blocked, blocker.id) in blocks:
            continue
        blocks.add(pair)
    return sorted(blocks)


# ---------------------------------------------------------------- entrypoints


def generate(n_users: int, seed: int = 42) -> Dataset:
    min_users = 2000
    if n_users < min_users:
        raise ValueError(f"--users must be >= {min_users} (persona neighborhoods need room)")
    rng = random.Random(seed)
    cities = build_cities()
    companies = build_companies(random.Random(rng.random()), cities, n_users)
    schools = build_schools(random.Random(rng.random()), cities)
    names = Names(seed)
    users, personas, specials = build_users(
        random.Random(rng.random()), n_users, cities, companies, schools, names
    )
    log.info("seed.users_built", users=len(users))
    excluded = set(personas.values())  # personas get hand-wired edges only
    g, pools = build_graph(random.Random(rng.random()), users, excluded)
    wire_personas(random.Random(rng.random()), users, g, pools, personas, specials)
    log.info("seed.graph_built", edges=len(g.edges))
    blocks = build_blocks(random.Random(rng.random()), users, g, excluded | set(specials.values()))
    return Dataset(seed, cities, companies, schools, users, g.edges, blocks, personas, specials)


def _edge_time(a: User, b: User) -> datetime:
    start = max(a.created_at, b.created_at)
    offset = timedelta(days=(a.id * 7919 + b.id * 104729) % 400)
    return min(start + offset, SNAPSHOT)


def write_csv(ds: Dataset, out: Path) -> dict[str, int]:
    out.mkdir(parents=True, exist_ok=True)
    deg = ds.degrees()
    by_id = {u.id: u for u in ds.users}
    counts: dict[str, int] = {}

    def write(name: str, header: list[str], rows: Iterable[tuple[Any, ...]]) -> None:
        n = 0
        with (out / f"{name}.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(header)
            for row in rows:
                w.writerow(row)
                n += 1
        counts[name] = n

    write(
        "cities",
        ["id", "name", "country", "lat", "lon"],
        ((c.id, c.name, c.country, c.lat, c.lon) for c in ds.cities),
    )
    write(
        "companies",
        ["id", "name", "industry", "size_bucket"],
        ((c.id, c.name, c.industry, c.size_bucket) for c in ds.companies),
    )
    write("schools", ["id", "name", "city_id"], ((s.id, s.name, s.city_id) for s in ds.schools))
    ts = SNAPSHOT.isoformat()
    write(
        "users",
        [
            "id",
            "handle",
            "full_name",
            "headline",
            "title",
            "company_id",
            "school_id",
            "city_id",
            "bio",
            "is_private",
            "connection_count",
            "version",
            "created_at",
            "updated_at",
        ],
        (
            (
                u.id,
                u.handle,
                u.full_name,
                u.headline,
                u.title,
                u.company_id,
                u.school_id,
                u.city_id,
                u.bio,
                "t" if u.is_private else "f",
                deg.get(u.id, 0),
                1,
                u.created_at.isoformat(),
                ts,
            )
            for u in ds.users
        ),
    )

    def connection_rows() -> Iterator[tuple[int, int, str]]:
        for a, b in sorted(ds.edges):
            t = _edge_time(by_id[a], by_id[b]).isoformat()
            yield a, b, t
            yield b, a, t

    write("connections", ["user_id", "other_id", "created_at"], connection_rows())
    write("blocks", ["blocker_id", "blocked_id", "created_at"],
          ((a, b, ts) for a, b in ds.blocks))  # fmt: skip

    manifest = {"seed": ds.seed, "users": len(ds.users), "personas": ds.personas,
                "specials": ds.specials, "counts": counts}  # fmt: skip
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
    return counts
