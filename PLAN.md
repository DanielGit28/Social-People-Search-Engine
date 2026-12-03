# EulerPhi Take-Home — Social People Search Engine

> **Build plan for Claude Code.** Read this whole file before writing any code. Work phase by phase (Section 16). At the end of each phase, run the checks in "Done when", commit, and tick the phase in Section 16.

---

## 0. Context

- **Candidate:** Daniel (backend engineer). **Company:** EulerPhi, a pre-seed social platform.
- **Assignment:** build a **working prototype** of a complex people-search engine for a social platform (think LinkedIn/Instagram search). It shows people who are known, close, and recommended first. It must cover **data storage, data processing, and cloud infrastructure**, and come with an **architecture diagram generated with Archify** (https://github.com/tt-a1i/archify).
- **Deadline:** repo sent **Wed Dec 2, 2026** (Thu Dec 3 as buffer). It is presented live in the next interview.
- **Audience:** a pre-seed startup. **Pragmatism matters as much as scale:** cheap to run today, with a clear path to 10× and 100×.

## 1. Goals, non-goals, targets

### Functional goals
1. **Typeahead people search:** prefix, typo-tolerant, accent-insensitive (`jose rodri` → "José Rodríguez").
2. **Full search** with filters: company, school, city, title keyword. Cursor pagination.
3. **Personalized ranking.** The same query gives different order for different viewers. Every result returns **explainable reasons**: `1st degree`, `12 mutual connections`, `Also at Kodama Labs`, `Studied at UCR`, `Near you (Heredia)`.
4. **People You May Know (PYMK):** friends-of-friends plus shared company/school/city, scored and explained.
5. **Near-real-time updates.** A profile edit or new connection shows up in search/PYMK within seconds, through the event pipeline.
6. **Privacy and safety:** blocked users (either direction) never appear, **effective immediately** for the two users involved. Private profiles are visible only to their 1st-degree connections.
7. **Search signals:** clicks and impressions flow back into a popularity feature.
8. **Stretch:** hybrid semantic search (BM25 + embeddings), e.g. "backend engineers in Heredia".

### Non-goals (state these explicitly in the README)
- Real authentication. The viewer is chosen by an `X-Viewer-Id` header (a "view as" demo switcher). An ADR describes the prod approach.
- Connection request/accept workflow. `POST /connections` creates an accepted connection immediately.
- Multi-region, HA, autoscaling in the demo environment. These are described in the doc as the target prod architecture.
- Real people or real companies. All data is synthetic and fictional.

### SLOs (measured and reported in the README)
| Metric | Target |
|---|---|
| Typeahead latency | p95 < 100 ms (server-side) |
| Search latency | p95 < 200 ms (server-side) |
| Index freshness (DB commit → searchable) | p95 < 5 s |
| PYMK refresh after new connection | < 60 s for both users |
| Block takes effect for the two users | immediately (next request) |
| Demo dataset | 200K users, ~4M directed connection rows |

### Known, accepted staleness (document in ARCHITECTURE.md)
- Cursor pagination reads from a cached ranked list pinned to the index generation of page 1. If that entry expires mid-pagination (60 s), the list is recomputed and order can shift slightly.
- (Resolved in P3: a profile edit or private flip used to stay visible in *other* viewers' caches until TTL. Cache keys now include the index generation `gen:index`, bumped by the indexer on every applied batch.)

## 2. Tech stack

| Layer | Choice | Notes |
|---|---|---|
| Language | **Python 3.12** | `uv` workspace monorepo, `ruff` (lint + format), `mypy` (lenient), `pytest` |
| API | **FastAPI** + Uvicorn, Pydantic v2 | async throughout |
| DB | **PostgreSQL 16** | SQLAlchemy 2.x (async) + `psycopg` 3, **Alembic** migrations |
| Streaming | **Apache Kafka (KRaft, single broker)** | `confluent-kafka` client, idempotent producer |
| Search | **OpenSearch** | `opensearch-py`. Use the latest version Amazon OpenSearch Service offers (check `aws opensearch list-versions`); match the local Docker image to it |
| Cache / graph features | **Valkey 8 / Redis 7+** | `redis-py` asyncio. Needs `SINTERCARD` (≥ 7.0) |
| Embeddings (stretch) | `fastembed` (ONNX, no torch), multilingual 384-dim model, e.g. `paraphrase-multilingual-MiniLM-L12-v2`. Verify it's in fastembed's supported list; otherwise pick another multilingual ≤384-dim model | Behind a provider interface so **Bedrock Titan Embeddings v2** can be swapped in |
| Logging | `structlog` JSON | see Section 10 |
| Frontend | **Vite + React + TypeScript + Tailwind** | static build → S3 + CloudFront |
| IaC | **Terraform** (AWS provider ≥ 5), local state | `infra/terraform` |
| Load test | **k6** | `loadtest/` |
| Diagrams | **Archify** | install per `https://raw.githubusercontent.com/tt-a1i/archify/main/llms.txt`. **Verify it works in P0.** |

**One Python Docker image** for every backend process (`api`, `outbox-relay`, `indexer`, `graph-worker`, `signals-worker`, `seed`). Different `command:` per service. This keeps build and deploy simple.

## 3. Repository layout

The repository root is this repo (`Social-People-Search-Engine`).

```
./
├── PLAN.md                  # this file (keep the progress checklist updated)
├── README.md                # what, why, run locally, run on AWS, results
├── ARCHITECTURE.md          # design deep-dive (Section 15)
├── DEMO.md                  # 10-minute demo script
├── Makefile                 # all common commands (Section 13)
├── docker-compose.yml       # full local stack
├── .env.example
├── pyproject.toml           # uv workspace root
├── packages/
│   └── core/                # shared lib: config, logging, db models, events, redis keys, os client, ranking
├── services/
│   ├── api/                 # FastAPI app
│   └── workers/             # outbox_relay, indexer, graph_worker, signals_worker
├── seed/                    # synthetic data generator, loader, bootstrap jobs
├── frontend/                # Vite React app
├── infra/
│   ├── terraform/           # modules: network, app_host, rds, cache, opensearch, cdn, observability, budget
│   └── deploy/              # docker-compose.prod.yml, user_data, deploy scripts
├── loadtest/                # k6 scripts + results
├── eval/                    # golden queries + relevance eval script
└── docs/
    ├── adr/                 # architecture decision records
    └── diagrams/            # Archify outputs
```

## 4. Data model (PostgreSQL, the source of truth)

Use **`BIGINT` integer IDs** everywhere. Redis intsets and OpenSearch `terms` filters depend on it.

```
companies(id BIGINT PK, name TEXT, industry TEXT, size_bucket TEXT)
schools(id BIGINT PK, name TEXT, city_id BIGINT)
cities(id BIGINT PK, name TEXT, country TEXT, lat DOUBLE, lon DOUBLE)

users(
  id BIGINT PK, handle TEXT UNIQUE, full_name TEXT, headline TEXT, title TEXT,
  company_id BIGINT FK, school_id BIGINT FK, city_id BIGINT FK,
  bio TEXT, is_private BOOL DEFAULT false,
  connection_count INT DEFAULT 0,
  version BIGINT NOT NULL DEFAULT 1,          -- bumped on EVERY change to the row (incl. connection_count); used for idempotent indexing
  created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ
)

connections(user_id BIGINT, other_id BIGINT, created_at TIMESTAMPTZ,
            PRIMARY KEY (user_id, other_id))  -- stored in BOTH directions
  + index on (other_id)

blocks(blocker_id BIGINT, blocked_id BIGINT, created_at TIMESTAMPTZ,
       PRIMARY KEY (blocker_id, blocked_id))

outbox(
  id BIGSERIAL PK, aggregate_type TEXT, aggregate_id BIGINT,
  event_type TEXT, payload JSONB, trace_id TEXT,
  created_at TIMESTAMPTZ DEFAULT now(), published_at TIMESTAMPTZ NULL
)
  + partial index on (id) WHERE published_at IS NULL
```

**Rules:**
- Every write endpoint changes domain tables **and** inserts its outbox row(s) **in the same transaction** (transactional outbox pattern).
- **`users.version` is the only version the search index trusts.** Anything that changes an indexed field bumps it. Example: creating or deleting a connection runs `UPDATE users SET connection_count = connection_count ± 1, version = version + 1` for **both** users in the same transaction, and emits a `user.updated` outbox row for each, in addition to the `connection.*` event.

## 5. Event pipeline (Kafka)

### Topics (6 partitions each, RF=1 in demo, 7-day retention)
| Topic | Key | Producer | Consumers |
|---|---|---|---|
| `users.changed` | user_id | outbox relay | indexer, graph-worker (feature hash) |
| `connections.changed` | smaller user_id of the pair | outbox relay | graph-worker |
| `blocks.changed` | smaller user_id of the pair | outbox relay | graph-worker |
| `search.events` | viewer_id | API (direct, fire-and-forget) | signals-worker |
| `*.dlq` | same | consumers on poison messages | — (inspected manually) |

The indexer does **not** consume `connections.changed`: count changes reach it as `user.updated` with a bumped version (Section 4).

### Event envelope (Pydantic model in `packages/core/events.py`)
```json
{
  "event_id": "uuid",
  "event_type": "user.updated | user.created | connection.created | connection.deleted | block.created | search.impression | search.click",
  "schema_version": 1,
  "occurred_at": "ISO-8601",
  "trace_id": "propagated from the originating request",
  "payload": { ... }
}
```
`trace_id` is also set as a **Kafka header**.

### Processes
- **outbox-relay:** **single instance** (it preserves per-key order). Loop: `SELECT ... FROM outbox WHERE published_at IS NULL ORDER BY id LIMIT 500 FOR UPDATE SKIP LOCKED` → produce (idempotent producer, `acks=all`) → flush → mark `published_at`. Delivery is at-least-once. Log batch size and relay lag. Scaling the relay is covered in the ADR (partition the outbox by key hash).
- **indexer:** consumes `users.changed`. Loads the **current** user row plus joined company/school/city names, then writes the **full document** to OpenSearch using **`version_type=external` with `users.version`**, so out-of-order or replayed events can never overwrite newer data. Version conflicts (409) count as success (already applied). **No other process writes to the index**, so external versioning stays sound. Uses bulk API with micro-batches (≤ 200 docs or 250 ms). Logs `index.applied` with `freshness_ms = now - occurred_at`.
- **graph-worker:** handlers treat the event as a **"pair X changed" notification and read the pair's current truth from Postgres**, then apply that state to Redis. Replays, duplicates, and reordering all converge to the DB state by construction.
  - `connection.created/deleted` → read whether `(a,b)` exists in `connections`; `SADD` or `SREM` on `conn:{a}` / `conn:{b}` accordingly. Recompute PYMK for a and b now. Bump `ver:{a}` and `ver:{b}`. Mark each of their friends' PYMK stale (`SADD pymk:stale ...`), recomputed lazily on read.
  - `block.created` → read both directions from `blocks`; set `blk:{a}` ∋ b and `blk:{b}` ∋ a (merged both directions); bump versions. (The API already applied this synchronously; see Section 11. The worker is the reconciler.)
  - `user.updated` → refresh `feat:{id}` hash from the DB row.
- **signals-worker:** consumes `search.events`. On click: `ZINCRBY clicks:d:{yyyymmdd} 1 {result_id}` (daily ZSET, TTL 8 days). Every 60 s: `ZUNIONSTORE pop:7d` over the last 7 daily keys. **Popularity lives only in Redis.** The re-ranker reads it with `ZMSCORE pop:7d` in the same pipeline as the other features. It is **never** written to OpenSearch, since that would conflict with external versioning.

**Consumer standards:** manual commits after successful processing, max 3 retries with backoff, then DLQ. Graceful shutdown on SIGTERM. Each consumer exports a lag gauge (Section 10).

## 6. Search index (OpenSearch)

- Index `people_v1` behind alias **`people`** (supports zero-downtime reindex; explain this in the ADR).
- Analyzers:
  - `name_text`: standard tokenizer + lowercase + `asciifolding`
  - `name_prefix` (index-time): standard + lowercase + asciifolding + `edge_ngram(2..15)`; search-time uses `name_text`
- Mapping (key fields):
  `id` (long), `handle` (keyword), `full_name` (text `name_text`, subfields `.prefix` `name_prefix`, `.keyword`), `headline` (text), `title` (text + keyword), `company_id/school_id/city_id` (long), `company_name/school_name/city_name` (text + keyword), `country` (keyword), `location` (geo_point), `is_private` (boolean), `connection_count` (integer), `version` (long), *(stretch)* `embedding` (knn_vector, 384, HNSW, cosine). **No `popularity` field**: it's in Redis (Section 5).
- **Typeahead query:** `bool.should` (minimum 1) of:
  - `match` on `full_name.prefix` with **`operator: and`** (every typed token must prefix-match: `jose rodri` ≠ every José), boost 3
  - `match` on `full_name` with **`fuzziness: AUTO, prefix_length: 1, operator: and`** (an analyzed query, so accents/case are folded before fuzzing; never a raw `fuzzy` term query), boost 1.5
  - `match_bool_prefix` on `handle`, boost 2; `match` on `title` / `company_name`, boost 0.5
  → top **50** candidates.
- **Search query:** `bool` with `multi_match` (best_fields + phrase boost) over name/headline/title/company/school, filters as `term` clauses → top **200** candidates.
- **Privacy filter, applied inside OpenSearch so top-k stays correct:**
  - `must_not: terms(id, blk:{viewer})`
  - `filter: bool.should[ term(is_private=false), terms(id, conn:{viewer}) ]` with `minimum_should_match: 1`
  - Exclude the viewer themself.
  - (`terms` max is 65,536 by default; the largest demo degree is ~1,500.)

## 7. Ranking (re-rank stage in the API)

Two stages: **retrieve** (OpenSearch, text relevance + privacy) → **re-rank** (social graph features from Redis).

For each candidate `c` and viewer `v`:
- `text` = OpenSearch score normalized to [0,1] within the candidate set (divide by max score)
- `deg1` = `c ∈ conn:{v}` (`SMISMEMBER`, one call for all candidates)
- `mutuals` = `SINTERCARD 2 conn:{v} conn:{c} LIMIT 1000`, **pipelined** for all candidates in one round trip (the `LIMIT` bounds the cost for hub users)
- `deg2` = `mutuals > 0 and not deg1`
- `same_company / same_school / same_city` from `feat:{v}` vs candidate doc fields
- `pop` = `ZMSCORE pop:7d` for candidates, normalized (log-scaled, divided by max)

```
social = 3.0*deg1 + 1.5*deg2 + 0.8*ln(1+mutuals)
       + 0.7*same_company + 0.5*same_school + 0.4*same_city + 0.3*pop
gate   = 1 if text >= TEXT_FLOOR (0.3) else 0
score  = 1.0*text + gate * social
```
- **Text-relevance gate:** social signals boost only candidates that actually match the query well. A weak fuzzy match (a friend named "Mario" for `maría`) can't outrank a strong exact match just for being a friend. The golden eval includes a case for this.
- Weights and `TEXT_FLOOR` live in config (`RANKING_WEIGHTS` env/JSON) so they can be tuned live in the demo.
- Response includes `degree`, `mutual_count`, `reasons[]` (human-readable, top 3), and with `debug=1`, the per-feature `score_breakdown` (including the gate).
- Keep ranking a **pure function** in `packages/core/ranking.py` (features in → scores + reasons out), 100% unit tested.

## 8. PYMK

- Candidates for `u` = union of `conn:{f}` for f in `conn:{u}` (cap: sample at most 200 friends, preferring smaller sets), minus `u`, minus `conn:{u}`, minus `blk:{u}`. Mutual counts come from counting occurrences across the fetched friend sets (pipelined `SMEMBERS`, `Counter` in Python). Plus up to 100 users from the same company/school (via OpenSearch `term` query, with the same privacy filter) as cold-start candidates.
- Score = `1.0*ln(1+mutuals) + 0.6*same_company + 0.4*same_school + 0.3*same_city + 0.1*pop`. Same reasons format. Scoring is a pure function in `packages/core`.
- Store the top 50 in `pymk:{u}` (ZSET, TTL 24 h), plus reasons in `pymk:r:{u}` (HASH id → JSON).
- At read time, filter out anyone now in `conn:{u}` or `blk:{u}`, so a stale list never shows a blocked or already-connected user.
- **Compute strategy:** event-driven for directly affected users; **lazy on read** if missing or stale; batch precompute only for demo personas at seed time. The ADR explains why at scale this becomes an offline Spark/EMR job with incremental updates.

## 9. Redis / Valkey key design

| Key | Type | Purpose |
|---|---|---|
| `conn:{id}` | SET of ints | 1st-degree connections (intset-encoded → compact) |
| `blk:{id}` | SET of ints | blocked either direction |
| `feat:{id}` | HASH | company_id, school_id, city_id (viewer features) |
| `ver:{id}` | INT | viewer cache version; `INCR` on any graph change |
| `gen:index` | INT | index generation; `INCR` by the indexer after each applied batch |
| `c:s:{viewer}:{ver}:{gen}:{sha1(query+filters)}` | STRING (JSON) | ranked candidate list for search, TTL 60 s (pages are slices of it; cursors pin `gen`) |
| `c:t:{viewer}:{ver}:{gen}:{limit}:{prefix}` | STRING (JSON) | typeahead cache, TTL 30 s |
| `pymk:{id}` / `pymk:r:{id}` | ZSET / HASH | PYMK results, TTL 24 h |
| `pymk:stale` | SET | users needing lazy recompute |
| `clicks:d:{yyyymmdd}` | ZSET | daily click counts, TTL 8 days |
| `pop:7d` | ZSET | rolling 7-day clicks, rebuilt every 60 s by signals-worker |
| `rl:{client_ip}:{minute}` | INT | fixed-window rate limit (e.g. 600 req/min) |
| `events:recent` | LIST | last 50 pipeline events for the debug feed (`LPUSH` + `LTRIM`) |

**Cache invalidation via versioned keys:** never SCAN/DEL. Bumping `ver:{viewer}` makes old keys unreachable, and they expire through TTL. Explain this in an ADR.

**Client IP for rate limiting:** behind CloudFront every request comes from a CloudFront IP. Derive `client_ip` from `CloudFront-Viewer-Address` (forwarded by the origin request policy), falling back to the right-most untrusted `X-Forwarded-For` entry, then the socket peer locally. One helper, unit tested.

## 10. Logging and observability

- **structlog JSON** to stdout in every process. Common fields: `ts, level, service, env, trace_id, event, duration_ms`. Pretty console renderer when `ENV=local`.
- **Trace propagation:** API middleware reads `X-Request-ID` or generates one, binds it to contextvars, and returns it as a response header. It's stored in `outbox.trace_id`, then becomes a Kafka header, which consumers bind before handling. **One profile edit must be traceable API → outbox → Kafka → indexer → OpenSearch by grepping a single trace_id.** Show this in the demo.
- **Key log events:**
  - `search.completed` {viewer_id, query_hash, query_len, filters, cache_hit, candidates, os_ms, rerank_ms, total_ms, results, degraded}. Log the raw query only when `LOG_RAW_QUERIES=true` (default true locally, false in cloud), as a privacy touch.
  - `typeahead.completed` (same shape)
  - `outbox.published` {batch, oldest_age_ms}
  - `index.applied` {user_id, version, freshness_ms}
  - `pymk.recomputed` {user_id, candidates, ms, trigger=event|lazy|batch}
  - `consumer.lag` {group, topic, lag} every 15 s
  - errors with `exc_info`, and DLQ writes
- **Metrics:** emit **CloudWatch Embedded Metric Format (EMF)** objects in the logs, so CloudWatch extracts metrics with no agent and no extra infra: `SearchLatency`, `TypeaheadLatency`, `CacheHit`, `IndexFreshness`, `ConsumerLag`, `Errors`. Dimensions: `service`, `env`.
- **API debug:** `debug=1` returns `timings` and `score_breakdown`. `GET /v1/debug/recent-events` returns the last 50 pipeline events (`events:recent`), so the frontend can show events flowing live.
- **Health:** `/health` (liveness), `/ready` (checks PG, Redis, OpenSearch, Kafka).
- **Cloud:** Docker `awslogs` log driver → CloudWatch log groups `/eulerphi/{service}` (7-day retention). A Terraform CloudWatch **dashboard** shows p50/p95/p99 latency, cache hit ratio, index freshness, consumer lag, and errors.

## 11. API contract (v1)

All endpoints accept `X-Viewer-Id`. Errors use RFC 7807 problem JSON. OpenAPI is served at `/docs`.

| Method | Path | Notes |
|---|---|---|
| GET | `/v1/typeahead?q=&limit=8` | min 2 chars, cache 30 s |
| GET | `/v1/search?q=&company_id=&school_id=&city_id=&mode=keyword\|hybrid&cursor=&limit=20&debug=0\|1` | cursor = opaque base64 of offset within the cached ranked list (max 200 results) |
| GET | `/v1/users/{id}` | respects privacy/blocks relative to the viewer |
| PATCH | `/v1/users/{id}` | edit headline/title/company/city/is_private → bump version + outbox `user.updated` |
| POST | `/v1/users` | create a user (demo: appears in search within seconds) |
| GET | `/v1/users/{id}/pymk?limit=10` | lazy compute if missing or stale |
| POST / DELETE | `/v1/connections` `{user_id, other_id}` | both directions + both users' count/version + outbox |
| POST | `/v1/blocks` `{blocked_id}` | DB + outbox in one transaction, **then synchronously** `SADD blk:*` both ways + `INCR ver:*` for both users (safety-critical, so it takes effect on the next request; the graph-worker reconciles) |
| POST | `/v1/events/search` `{type: impression\|click, query_hash, result_id, position}` | → Kafka directly |
| GET | `/v1/demo/personas` | the scripted demo users |
| GET | `/v1/debug/recent-events` | pipeline event feed |
| GET | `/health`, `/ready` | |

Search result item:
```json
{ "id": 123, "full_name": "María Rodríguez", "headline": "...", "title": "...",
  "company": "Kodama Labs", "city": "Heredia", "degree": 2, "mutual_count": 12,
  "reasons": ["12 mutual connections", "Also at Kodama Labs"], "score": 4.21,
  "score_breakdown": { ... only if debug=1 } }
```

## 12. Synthetic data (`seed/`)

`python -m seed generate --users 200000 --seed 42 --out data/` is **deterministic**, so local and cloud get identical data and personas.

- **Reference data (all fictional names):** ~40 cities (weighted: San José, Heredia, Alajuela, Cartago, Liberia, plus LatAm hubs such as CDMX, Bogotá, Medellín, Lima, Santiago, Buenos Aires, São Paulo, plus Madrid, Austin, Miami, NYC, SF). ~2,000 companies with power-law sizes and industries. ~150 schools.
- **Users:** Faker with `es_CR`/`es_MX`/`es_CO`/`pt_BR`/`en_US` locales weighted by city. Realistic titles and headlines from templates. 5% private profiles.
- **Graph (~4M directed rows ≈ 2M undirected edges):** a power-law degree per user (min 3, median ~15, a few > 1,500). Edges chosen 55% same company, 25% same school, 12% same city, 8% random. No self-edges or duplicates. ~0.5% blocks. `connection_count` computed at load time.
- **Deliberate name collisions** (the key demo moment): 15× "María Rodríguez", 12× "José Fernández", 10× "Daniel Mora", 8× "Ana Solís", spread across different companies/cities/networks. Also a few "Mario …" / "Marina …" near the personas, to exercise the text-relevance gate.
- **5 scripted personas** with handcrafted neighborhoods, for example:
  - `ana.backend` — backend engineer at "Kodama Labs", UCR-like school, Heredia
  - `luis.design` — designer at "Pura Vida Studio", San José
  - `sofia.data` — data scientist at "Andes Analytics", Medellín
  - `marco.founder` — founder, highly connected (a hub)
  - `newbie` — 0 connections (shows cold-start PYMK via company/school)
  Each persona sees a **different** "María Rodríguez" at #1 when typing `maria`. Write this down as golden expectations in `eval/golden.yaml`. Persona neighborhoods are injected **after** the random graph, so they're stable regardless of `--users`.
- **Loading:** CSV → Postgres via `COPY` (fast). Then the **bootstrap jobs**:
  - `seed bootstrap-index`: bulk-loads OpenSearch directly from Postgres (the **backfill path**, separate from the **streaming path** — explain both in ARCHITECTURE.md), also with `version_type=external`
  - `seed bootstrap-redis`: loads `conn:*`, `blk:*`, `feat:*` with pipelining
  - `seed bootstrap-pymk --personas`: precomputes PYMK for the personas
  - Target: full seed + bootstrap in < 15 min on the cloud box. Log progress.

## 13. Local development

`docker-compose.yml` services: `postgres`, `valkey`, `kafka` (KRaft, `apache/kafka`), `kafka-init` (creates topics), `opensearch` (single node, security plugin disabled locally), `opensearch-dashboards` (profile `tools`), `kafka-ui` (profile `tools`), `api`, `outbox-relay`, `indexer`, `graph-worker`, `signals-worker`, `frontend` (Vite dev server).

Makefile targets (minimum):
```
make up / down / logs / ps
make migrate                 # alembic upgrade head
make seed USERS=200000       # generate + load + bootstrap (use USERS=20000 for fast local dev)
make test / lint / fmt
make eval                    # relevance eval on golden queries
make loadtest TARGET=http://localhost:8000
make trace ID=<trace_id>     # grep all services' logs for one trace
make cloud-plan / cloud-up / cloud-deploy / cloud-seed / cloud-down   # see Section 14
```

## 14. AWS deployment (Free plan account, $120 credits, region `us-east-1`)

### Constraint
This account is on the **AWS Free plan**. **Amazon MSK is a Paid-plan-only service**, so **Kafka runs self-hosted (KRaft, single broker) in Docker on the EC2 app host**. Everything else is managed. The ADR describes the prod path: MSK across 3 AZs.

**Risk: other Free-plan restrictions are unverified.** Run an early **smoke test** (see phase P3.5): `terraform apply` of network + ElastiCache + OpenSearch only (the exact instance types below), confirm creation succeeds, then destroy. Cost: well under $1. **Requires Daniel's explicit yes.**

### Topology
```
User ── HTTPS ──> CloudFront
                   ├── default behavior ──> S3 (frontend build, Origin Access Control)
                   └── /v1/*, /health ───> EC2 app host :80 (caching disabled)
                                            │  docker compose: api (uvicorn, 2 workers), outbox-relay,
                                            │  indexer, graph-worker, signals-worker, kafka (EBS volume, 1 GB heap)
                   private subnets ─────────┼──> RDS PostgreSQL 16 (db.t4g.micro, 20 GB gp3, single-AZ)
                                            ├──> ElastiCache Valkey (cache.t4g.small, single node)
                                            └──> OpenSearch Service (t3.small.search, 1 node, no standby,
                                                 VPC domain; use t3.medium.search if the embeddings stretch is on)
```

### Terraform modules (`infra/terraform/`)
- **network:** VPC, 2 public + 2 private subnets across 2 AZs. **No NAT gateway** (cost). EC2 in a public subnet (it has a public IP, so it can reach ECR/SSM/CloudWatch without NAT). Managed services in private subnets (they need no internet).
- **app_host:** EC2 **t3.large** (Amazon Linux 2023, 30 GB gp3 root + 20 GB gp3 for Kafka data). An IAM instance profile grants: SSM Session Manager (no SSH keys, no port 22), ECR pull, CloudWatch Logs write, SSM Parameter Store read. `user_data` installs Docker + the compose plugin. Security group: **inbound :80 only from the CloudFront origin-facing managed prefix list**. The prefix list counts as ~55 rules toward the 60-rule SG limit, so this SG is dedicated to it; other rules go in a second SG.
- **rds:** Postgres 16, not publicly accessible, SG allows only the app-host SG. Password generated by Terraform and stored in **SSM Parameter Store SecureString** (free, unlike Secrets Manager).
- **cache:** ElastiCache Valkey, SG from the app host only.
- **opensearch:** VPC domain. Access policy allows the VPC. SG from the app host only. Create the OpenSearch service-linked role if missing. Encryption at rest + node-to-node + HTTPS enforced.
- **cdn:** S3 bucket (private) + CloudFront with OAC, two origins as above. The API behavior uses the managed `CachingDisabled` cache policy and `AllViewerExceptHostHeader` origin request policy, and forwards `CloudFront-Viewer-Address` (for rate limiting).
- **ecr:** one repository `eulerphi/backend`.
- **observability:** log groups (7-day retention), CloudWatch dashboard, alarms on API 5xx and consumer lag (SNS email optional).
- **budget:** **AWS Budget $40/month** with alerts at 50% / 80% / 100%.
- Tag every resource `Project=eulerphi-takehome`, `Owner=daniel`, `Env=demo`.

### Deploy flow
- `make cloud-up` → `terraform apply` (**ask Daniel before running; never apply or destroy without explicit confirmation**)
- `make cloud-deploy` → build the image, push to ECR, `aws s3 sync` the frontend build, CloudFront invalidation, then `aws ssm send-command` on the host: write `.env` from Parameter Store, `docker compose -f docker-compose.prod.yml pull && up -d`, run migrations.
- `make cloud-seed` → SSM command running the `seed` container (generate → COPY into RDS → bootstrap index / redis / pymk).
- `make cloud-down` → `terraform destroy` (after the interview).

### Cost estimate (verify in AWS Pricing Calculator before applying)
| Resource | ~$/day |
|---|---|
| EC2 m7i-flex.large (Free plan: t3.large not allowed) + 50 GB gp3 + public IPv4 | ~2.55 |
| RDS db.t4g.micro + 20 GB | ~0.45 |
| ElastiCache cache.t4g.small | ~0.80 |
| OpenSearch t3.medium.search + 10 GB (S1 vectors) | ~1.80 |
| S3 + CloudFront + CloudWatch | ~0.10 |
| **Total** | **~$5.7/day → ~$40 for a week** (deployed 2026-12-03) |

Bring the environment up **Tuesday**, keep it running through the interview, and destroy it afterwards.

## 15. Documentation deliverables

- **README.md:** pitch (3 lines), feature list, quickstart (`make up && make migrate && make seed USERS=20000`), cloud URL, SLO results table (measured), load-test summary, repo map, non-goals.
- **ARCHITECTURE.md**, the centerpiece for the interview:
  1. Problem and requirements (including the SLOs and accepted staleness)
  2. High-level architecture (Archify diagram)
  3. Read path step by step: cache → retrieve → privacy → re-rank (with text gate) → explain
  4. Write path step by step: transactional outbox → Kafka → consumers, idempotency via external versioning and DB-truth reconciliation, at-least-once + idempotent = effectively-once; why blocks are also applied synchronously
  5. Backfill vs streaming indexing; alias-based zero-downtime reindex; single-writer rule for the index
  6. Ranking model and why it's explainable; how it would evolve (learning-to-rank on click logs)
  7. PYMK: event-driven + lazy + batch; how it becomes Spark/EMR at scale
  8. Caching strategy (versioned keys)
  9. Privacy model
  10. Observability (trace through the pipeline, EMF metrics, dashboard)
  11. Failure modes: Kafka down (outbox buffers; no data loss), OpenSearch down (degrade to Postgres name lookup + friends), Redis down (skip re-rank, text-only ranking, privacy filters from Postgres), poison messages (DLQ)
  12. **Scaling path table:** demo (200K users) → 10× (2M) → 100× (20M+): MSK multi-AZ, OpenSearch multi-node with dedicated masters and shards by user-ID hash, Redis cluster mode, ECS/EKS autoscaling, graph features precomputed offline, read replicas, multi-region later
  13. Cost: demo cost vs projected cost at 10×
- **docs/adr/** (short: context → decision → consequences):
  - 0001 Transactional outbox vs dual writes vs Debezium CDC
  - 0002 OpenSearch vs Postgres FTS vs Typesense/Meilisearch
  - 0003 Social re-rank with Redis sets vs a graph DB (Neptune)
  - 0004 Self-hosted Kafka on EC2 for the demo (Free-plan constraint) vs MSK in prod
  - 0005 PYMK compute strategy (event + lazy + batch)
  - 0006 Cache invalidation with versioned keys
  - 0007 Viewer identity via header for the demo; prod auth approach
  - 0008 (if built) Hybrid semantic search
- **Archify diagrams** in `docs/diagrams/`: (1) system overview, (2) search read path, (3) write/indexing path, (4) AWS deployment topology. Embed or link them in ARCHITECTURE.md.
- **DEMO.md:** a 10-minute script (Section 17).

## 16. Phases and progress checklist

> Claude Code: tick each box when "Done when" passes, then commit (`feat(phase-N): ...`). Run `make lint test` before every commit. Never commit secrets or `.env`.

**Cut line (agreed up front):** S1 is built only if P0–P6 are done by Mon night. If time runs short, P6 shrinks to "Redis down → text-only ranking" plus EMF latency metrics. The frontend (P5) keeps its full half-day: it *is* the demo.

- [x] **P0 — Skeleton and local stack** *(Fri)*
  uv workspace, Dockerfile, docker-compose with all infra, `core` config + logging, FastAPI `/health` `/ready`, Makefile, ruff/pytest wired, CI-less but `make lint test` green. **Also verify Archify installs and renders a trivial diagram.**
  **Done when:** `make up` brings everything healthy, `/ready` returns all-green, and Archify produces a test diagram.

- [x] **P1 — Schema and synthetic data** *(Sat AM)*
  Alembic migrations (Section 4), generator (Section 12), COPY loader, personas, `eval/golden.yaml`.
  **Done when:** `make seed USERS=20000` loads in < 2 min; row counts and degree distribution printed; personas exist.

- [x] **P2 — Event pipeline and indexing** *(Sat PM)*
  Event models, outbox writes in a shared unit-of-work helper, outbox-relay, topic init, indexer with external versioning, bootstrap-index, bootstrap-redis, graph-worker (connections/blocks/features, DB-truth reconciliation).
  **Done when:** PATCH a user → searchable change in < 5 s with one trace_id visible across api/relay/indexer logs (`make trace`). Replaying a topic from offset 0 changes nothing (idempotency test). Creating a connection updates `connection_count` in the index.

- [x] **P3 — Search API** *(Sun)*
  Typeahead + search query builders, privacy filters, re-ranker (pure function + Redis feature fetch with pipelining, text gate), reasons, caching with versioned keys, cursor pagination, rate limit (client-IP helper), `debug=1`, synchronous block application.
  **Done when:** unit tests for ranking/query builder/client-IP pass; golden eval passes (each persona's expected top-1 for `maria`, plus the gate case); a block hides the user on the very next request; local p95 under SLO on 20K users.

- [x] **P3.5 — AWS smoke test** *(after P3, ~30 min, needs Daniel's yes)*
  Minimal Terraform: network + ElastiCache + OpenSearch with the planned instance types. Apply, confirm, destroy.
  **Done when:** both services create successfully on the Free plan account (or alternatives are chosen and logged in Section 19).

- [x] **P4 — PYMK and signals** *(Mon AM)*
  PYMK compute (event/lazy/batch), endpoints, signals-worker (daily click ZSETs → `pop:7d`), `search.events` emission from the API, `pop` in the re-rank.
  **Done when:** connecting two personas updates both PYMK lists in < 60 s; `newbie` gets cold-start suggestions; clicks change `pop:7d`.

- [x] **P5 — Frontend** *(Mon PM)*
  Persona switcher; search bar with typeahead dropdown; result cards (initials avatar, name, headline, degree badge, mutuals, reasons); filter sidebar; PYMK panel with Connect; profile drawer with Edit; Debug drawer (timings, score breakdown, trace_id); Live pipeline feed (polls `/v1/debug/recent-events`). Clean, minimal, responsive.
  **Done when:** the full demo script (Section 17) works locally end to end.

- [ ] **P6 — Observability polish** *(Mon night)* — **deferred by Daniel (2026-12-03): not visible in the demo; presented as future work**
  EMF metrics, consumer lag reporter, DLQ handling, `LOG_RAW_QUERIES`, failure-mode degradations (Redis down → text-only ranking, etc.) with tests.
  **Done when:** stopping Redis keeps search working (degraded, flagged in the response), and logs show the degradation.

- [x] **S1 — Stretch: hybrid semantic search** *(built ahead of P6 at Daniel's call; ADR 0008 written in P9)*
  Embedding provider interface (fastembed default, Bedrock optional), embeddings at index time (bootstrap + streaming), OpenSearch hybrid query + normalization search pipeline, `mode=hybrid`, ADR 0008.
  **Done when:** "backend engineers in Heredia" returns relevant people who don't literally match all words.

- [x] **P7 — AWS infrastructure and deploy** *(Tue)* — live 2026-12-03 (200K users; `make cloud-eval` 14/14; write→searchable ~1.8 s; destroy with `make cloud-down` after the interview)
  Terraform modules (Section 14), prod compose, deploy/seed scripts, CloudWatch dashboard, budget.
  **Done when:** (after Daniel approves `apply`) the CloudFront URL serves the app; `make cloud-seed` completes with 200K users; the dashboard shows live metrics.

- [ ] **P8 — Load test and relevance eval** *(Tue PM)*
  k6 scenarios: typeahead-heavy mix (70% typeahead with realistic prefix sequences, 25% search, 5% PYMK) ramping to the max sustainable RPS. Report server-side p50/p95/p99 from logs/metrics, plus client-side. Relevance eval report.
  **Done when:** `loadtest/RESULTS.md` and the README SLO table are filled with real numbers.

- [ ] **P9 — Docs, diagrams, demo** *(Wed)*
  ARCHITECTURE.md, ADRs, Archify diagrams, DEMO.md, README final pass. Fresh clone → `make up && make migrate && make seed` works.
  **Done when:** Daniel can present from the docs alone.

## 17. Demo script (10 minutes, for DEMO.md)

1. **(1 min)** Problem + SLOs + architecture diagram.
2. **(2 min)** As `ana.backend`, type `mari` → typeahead. Open the debug drawer: cache miss, OpenSearch ms, re-rank ms. Type again → cache hit.
3. **(2 min)** Switch to `sofia.data`, same query → a different María at #1. Show the reasons and score breakdown. *"Same text relevance, different social context."*
4. **(2 min)** As `newbie`, show cold-start PYMK. Click **Connect** on a suggestion → the live pipeline feed shows `connection.created` flowing → PYMK refreshes in seconds.
5. **(1 min)** Edit a profile (new company) → searchable within seconds. Run `make trace ID=...` (or CloudWatch Logs Insights) to follow one trace_id across 4 services.
6. **(1 min)** Privacy: block someone → they disappear from results on the very next keystroke.
7. **(1 min)** Load-test numbers vs SLOs, cost per day, scaling path table, what I'd do next.

## 18. Working agreements for Claude Code

- Follow the phases in order. Don't jump ahead to the frontend or infra before P3 is green (P3.5 is the only exception: it's a risk check).
- Keep functions small and typed. Business logic (ranking, query building, PYMK scoring, event handling) goes in `packages/core` as pure, tested code.
- Prefer boring, well-known libraries. No new infrastructure components without an ADR.
- Every new behavior gets a test. Integration tests run against the compose stack (`pytest -m integration`).
- **Never** run `terraform apply`/`destroy` or anything that costs money without Daniel's explicit "yes".
- Never commit secrets. Use `.env.example` with placeholders only.
- When something in this plan is ambiguous or turns out wrong (a library version, a model name, an AWS limit), choose the simplest working option, note it in the "Decisions log" below, and keep going.

## 19. Decisions log

| Date | Decision | Why |
|---|---|---|
| 2026-11-27 | Search engine (not messaging) | Covers storage + processing + infra; more distinctive; plays to AI/embeddings background |
| 2026-11-27 | Python 3.12 backend | Search/LLM/embeddings ecosystem |
| 2026-11-27 | Self-hosted Kafka on EC2 | AWS Free plan excludes MSK |
| 2026-11-27 | No NAT gateway, CloudFront in front of EC2 | Cost; single HTTPS domain, no CORS, no ALB |
| 2026-11-27 | Popularity lives only in Redis (`pop:7d`), read at re-rank | Partial updates to OpenSearch would conflict with `version_type=external` |
| 2026-11-27 | Connection writes bump `users.version` + `connection_count` and emit `user.updated`; indexer is the single index writer | External versioning needs one strictly increasing version per doc |
| 2026-11-27 | Blocks applied to Redis synchronously in the API, worker reconciles | Safety feature must take effect on the next request |
| 2026-11-27 | Graph-worker reads pair state from Postgres instead of trusting event payloads | Replays/reordering converge to DB truth by construction |
| 2026-11-27 | Typeahead uses analyzed `match` with `operator: and` (+ fuzziness) instead of `multi_match` OR / raw `fuzzy` | Precision (`jose rodri` ≠ every José) and accent folding on fuzzy matches |
| 2026-11-27 | Text-relevance gate on social boosts | Weak fuzzy matches shouldn't outrank exact matches just for being friends |
| 2026-11-27 | Rate-limit key from `CloudFront-Viewer-Address` | Behind CloudFront the socket IP is always CloudFront's |
| 2026-11-27 | AWS smoke test (P3.5) before Tuesday | Free-plan restrictions on ElastiCache/OpenSearch are unverified |
| 2026-11-27 | Image pins: OpenSearch 3.3.2 (provisional), Kafka 4.1.2, Valkey 8.1, Postgres 16; uv `exclude-newer` two weeks back | No AWS CLI locally yet; confirm the OpenSearch version AWS offers in P3.5 and align |
| 2026-11-27 | `LOG_FORMAT` setting (auto/json/console); compose uses JSON | `make trace` greps JSON across services; host runs stay pretty |
| 2026-11-27 | Host ports: Valkey on 6380, Kafka external listener on 29092 | Host 6379 was already in use |
| 2026-11-27 | Costa Rican names: `es_MX` first names + a curated CR surname list | Faker has no `es_CR` locale |
| 2026-11-27 | FKs on `connections`/`blocks` → `users` (CASCADE) + no-self CHECKs; `users.id` is an identity column, sequence moved past seeded ids | Integrity at the source of truth; `POST /v1/users` can mint ids |
| 2026-11-27 | Seed runs in the backend image (`seed` compose job); CSVs in `data/<USERS>/` | Same path locally and on the cloud box; sizes don't overwrite each other |
| 2026-11-27 | Measured graph: p50 degree 19, mean ~21, ~4.2M directed rows at 200K (plan said median ~15) | Hits the ~4M row target; kept |
| 2026-11-27 | Persona friends exclude collision names and any Mari* first name; designated Marías/Mario are the only competitors | Makes the golden `maria` expectations deterministic |
| 2026-11-27 | Measured: `make seed` 11 s at 20K, 95 s at 200K (local) | Well under the 2 min / 15 min targets |
| 2026-11-27 | Standalone report SQL lives in `seed/src/seed/sql/*.sql` (loaded by `seed.queries.sql(name)`); short/dynamic statements and API/worker queries stay inline or in SQLAlchemy Core | Files are runnable in psql and reviewable on their own; inline keeps dynamic SQL and its parameters together |
| 2026-11-27 | Workers are synchronous (confluent-kafka + sync psycopg pool/redis/opensearch); the API stays async | confluent-kafka is sync anyway; blocking loops are simpler and easier to reason about |
| 2026-11-27 | Outbox payload stores the full event envelope (event_id, occurred_at, trace_id) | The relay forwards it verbatim; consumers get one schema |
| 2026-11-27 | Indexer bulk writes use `refresh=wait_for` | `index.applied.freshness_ms` then means "searchable", not just "acknowledged". Measured p50 ~1.0 s, p95 ~1.8 s |
| 2026-11-27 | Blocking also removes an existing connection (count/version bump + `connection.deleted`) | Matches user expectations; keeps graph and blocks disjoint |
| 2026-11-27 | Write authz in the demo: edit only yourself; connect/disconnect/block only on your own behalf (`X-Viewer-Id`) | Minimal rules that keep the demo honest without real auth |
| 2026-11-27 | Replay idempotency compares index docs+versions and `conn:/blk:/feat:` sets; `ver:*` excluded | Replays may bump cache versions (harmless cache invalidation) but must not change graph or index state |
| 2026-11-27 | Outbox rows pruned 1 day after publish | Keeps the table and its partial index small |
| 2026-11-27 | Local workers run under `watchfiles` for auto-restart on code changes | Dev convenience; prod compose runs the plain command |
| 2026-11-27 | `bootstrap-redis` FLUSHDBs by default | The backfill owns the keyspace; caches rebuild on demand |
| 2026-11-27 | AWS smoke test moved from P2.5 to P3.5 (after search) | Daniel wants read endpoints working first; still well before Tuesday |
| 2026-11-27 | P3 also adds `GET /v1/users/{id}` and `GET /v1/demo/personas` | Read endpoints to explore the data; personas list gives viewer ids for `X-Viewer-Id` |
| 2026-11-27 | Text gate is a hard cut (social boost × 0 below `text_floor`) instead of proportional | Proportional still let a 0.1-text friend beat an exact-match stranger (2.10 vs 1.00); hard cut is simpler to explain |

| 2026-11-27 | Cache keys include an index generation (`gen:index`, bumped per applied indexer batch); cursors pin the generation of page 1 | Without it, an edit stayed invisible in already-cached results for up to the TTL (breaks demo step 5). ADR 0006 must note: under constant writes at scale, bucket the generation per second |
| 2026-11-27 | Measured locally (20K users, ~1% cache hits): typeahead p95 61 ms, search p95 124 ms; `make eval` 28/28 | P3 done-when; formal numbers come from k6 in P8 |
| 2026-11-27 | `WATCHFILES_FORCE_POLLING` in local compose | Bind-mount file events don't reach the Docker VM on macOS, so hot reload never fired |
| 2026-12-02 | P3.5 smoke test passed: Free plan created ElastiCache Valkey 8.1 `cache.t4g.small` (5m40s) and OpenSearch `t3.small.search` 1 node, VPC, encryption at rest (17m54s); then destroyed | Planned instance types work as-is; no alternatives needed |
| 2026-12-02 | Keep OpenSearch at 3.3 on AWS (AWS offers up to 3.9) | Matches the local 3.3.2 image; the provisional pin is now confirmed |
| 2026-12-02 | OpenSearch service-linked role needs a propagation wait before CreateDomain (first apply failed 1 s after creating it) | P7 adds a `time_sleep` between the role and the domain |
| 2026-12-02 | Tooling on Windows: AWS CLI + Terraform via scoop; credentials via `aws login` | No Homebrew on Windows; short-lived credentials. Use a non-root admin identity before P7 |
| 2026-12-02 | PYMK compute lives in `core.pymk` (pure scoring) + `core.pymk_engine` (sync I/O), shared by graph-worker (event), API (lazy, via `asyncio.to_thread`) and seed (batch) | One implementation for all three triggers; the graph-worker is sync anyway |
| 2026-12-02 | PYMK candidate profiles come from OpenSearch with a suggestion filter (public only, minus self/connections/blocks) | Private profiles are visible only to 1st-degree connections, and a suggestion is never 1st-degree; reuses the index's privacy fields instead of another Postgres query |
| 2026-12-02 | PYMK read re-filters, re-hydrates and re-scores the stored ids (exact `SINTERCARD` mutuals, fresh profile fields and `pop`) | Profile edits, privacy changes, new blocks and new connections show on the next read without recomputing; the stored list only fixes *who* the candidates are |
| 2026-12-02 | `pymk:r:{id}` always holds `_at`/`_trigger`, even with zero suggestions | Marks "computed", so an empty list (isolated user) isn't recomputed on every read; also lets tests and the demo see which path ran |
| 2026-12-02 | PYMK endpoint only for yourself (`X-Viewer-Id` == path id) | Someone else's suggestions would reveal their network |
| 2026-12-02 | Event-driven PYMK recompute is best effort inside the graph-worker | Graph state is already applied; on failure both users are marked stale instead of failing (and replaying) the batch |
| 2026-12-02 | Clicks counted effectively-once: a Lua script does `SET sig:seen:{event_id} NX` + `ZINCRBY` atomically; clicks land on the event's own UTC day | Replays/redeliveries never double count, and a crash can't mark an event seen without counting it |
| 2026-12-02 | Search events: fire-and-forget producer in the API (acks=1, no idempotence), no outbox | Not a domain write; losing a click on a broker hiccup is acceptable |
| 2026-12-02 | Consumer `Runner` gained a `tick` hook (periodic work, failures logged not raised) | `pop:7d` must rebuild every 60 s even when no events arrive |
| 2026-12-02 | `ranking.explain` and `normalize_pop` shared by search and PYMK; `to_candidates`/`to_item` moved to `core.search.results` | Same reasons wording and pop scaling everywhere |
| 2026-12-02 | Measured locally (20K users): PYMK read from stored list ~30–50 ms; lazy recompute for the hub (`marco.founder`, ~1,800 conns) 311 ms; `bootstrap-pymk` for 5 personas 4.6 s; connection → both users' PYMK recomputed by the graph-worker within seconds (test SLO 60 s); `make eval` 28/28 | P4 done-when |
| 2026-12-02 | `test_cache_hit_then_invalidated_by_graph_change` retries the back-to-back pair | Trailing events from earlier tests can bump `gen:index` between the two calls (a correct miss); flaked once in the full suite |
| 2026-12-02 | Frontend: Vite 8 + React 19 + TS 7 + Tailwind 4, no component library; `lucide-react` icons only. Same-origin `/v1` (Vite proxy locally, CloudFront in the cloud) | No CORS, no API URL baked into the build; boring, small dependency set (81 KB gzipped JS) |
| 2026-12-02 | P5 backend support: `GET /v1/debug/recent-events`, `GET /v1/reference/{companies,schools,cities}` (profile editor pickers), search `facets` over the whole ranked list + `company_id/school_id/city_id` on items, `query_hash` on search/typeahead (for click signals) | The filter sidebar needs ids and counts; the edit form needs a company picker (demo step 5) |
| 2026-12-02 | UI catches up after writes by re-reading at 1.2 / 3 / 6 s (latest state via a ref; cancelled on viewer switch) instead of polling | Writes are eventually consistent through the pipeline; an e2e run caught stale timers overwriting a newer viewer's results |
| 2026-12-02 | UI always requests `debug=1` and sends impressions for the top 10 of each search, clicks on open | The Debug panel is part of the demo; impressions/clicks feed `search.events` |
| 2026-12-02 | `make redis-rebuild` | Valkey isn't persisted locally; a Docker restart empties it (graph state + persona PYMK rebuilt from Postgres) |
| 2026-12-02 | Verified the Section 17 demo end to end in Edge (Playwright, scratch script) on 20K users: cache miss→hit, different María per persona, Connect → feed → PYMK refresh, edit indexed ~1.0 s after write, block gone on next request; mobile 390 px layout | P5 done-when |
| 2026-12-03 | P6 deferred; S1 built before P7 | Daniel's call: P6 isn't visible in a demo, S1 improves every descriptive search. P6 becomes "future work" in the presentation |
| 2026-12-03 | Embeddings: fastembed `minishlab/potion-multilingual-128M` (static model2vec, 256 dims), behind an `Embedder` protocol | Measured on CPU: ~23K profiles/s vs ~56/s for `paraphrase-multilingual-MiniLM-L12-v2` (200K users: seconds vs ~1 h); query embedding ~1 ms. Multilingual (ES/EN). Trade-off: weaker semantics, e.g. "ML" isn't understood as machine learning. A transformer or Bedrock Titan fits behind the same interface |
| 2026-12-03 | Embed only descriptive text (title, headline, company, industry, school, city, country), never the name; round vectors to 4 decimals; bake the model into the Docker image | Names carry no meaning for a semantic model and stay with BM25 + prefix; -62% bulk payload; no model download at container start (and none on AWS) |
| 2026-12-03 | New index `people_v2` (knn_vector HNSW, lucene, cosine; english-stemmed `title.en`/`headline.en`; `company_industry`); `ensure_index` never creates a second index under an existing alias (logs `index.outdated`; `make seed` moves it) | A second index under `people` would duplicate every hit |
| 2026-12-03 | Hybrid = OpenSearch `hybrid` query (descriptive BM25 + k-NN, same privacy/filters on both sides) + search pipeline `people-hybrid` (min_max, arithmetic mean; weights tuned to 0.7/0.3 below); `mode=hybrid` opt-in on `/v1/search`, the UI defaults to it with a Keyword toggle | Filters inside the k-NN clause keep privacy exact (no post-filter leaks). The keyword side is a per-term `multi_match` across fields (stopwords dropped, fuzzy, `2<75%`), so "backend engineers in Heredia" matches role in one field and city in another; plain keyword search finds 0 for it |
| 2026-12-03 | Hybrid ranking gates social boosts at 0.75 of the best text score (keyword mode: unchanged) | Hybrid scores are compressed into [0,1]; with the keyword gate a persona's Medellín colleagues outranked actual Heredia backend engineers |
| 2026-12-03 | Profiles with nothing descriptive (or only unknown words) get no vector; a query embedding to a zero vector runs as keyword | OpenSearch rejects zero vectors for cosine; the integration suite caught name-only users going to the DLQ |
| 2026-12-03 | Eval adds Precision@5 for descriptive hybrid queries (min 0.8) and runs the privacy "hidden" checks in both modes: `make eval` 46/46 | Sofía's "backend engineers in Heredia" has P@5 = 0.8: a Staff Backend Engineer in Liberia (right role, wrong city) at #5, because a city is a soft hint on the vector side. Accepted; a city-intent parser would fix it |
| 2026-12-03 | Measured locally (20K users): hybrid search warm ~85–235 ms server-side (query embedding ~1 ms); first k-NN query after a restart ~1 s (graph load); `bootstrap-index` 53 s with vectors (25 s without) | Index-time cost is the bulk payload, not the model. At 200K: ~8–9 min estimated |
| 2026-12-03 | P7 on the Free plan: **EC2 must be free-tier eligible** (`t3.large` refused at RunInstances). App host is `m7i-flex.large` (2 vCPU / 8 GB, same as t3.large, ~+$0.30/day). OpenSearch `t3.medium.search` was accepted | Allowed EC2 types: t3/t4g/t8i/t9g micro+small, c7i-flex.large, m7i-flex.large. The rest of the first apply had succeeded; a 6-resource re-apply finished it |
| 2026-12-03 | P7 layout: one Terraform root (`infra/terraform/demo`, one file per concern) instead of modules; deploy via `infra/deploy/cloud.sh` (local) + `host-deploy.sh` (on the host through SSM Run Command, files copied from a private deploy bucket); `.env` written on the host from SSM Parameter Store | One environment, so modules add indirection without reuse. No SSH, no secrets in the repo or in user_data |
| 2026-12-03 | Image: build as the non-root user (no final `chown -R`), model download before the source copy: 3.75 GB → 1.78 GB, and a code change pushes <1 MB of layers | The `chown -R` duplicated venv + model into another layer, and every code change re-pushed the model |
| 2026-12-03 | S1 tuned on 200K users (cloud): descriptive BM25 requires every term up to 3 terms (`3<75%`), name field weight 0.5 in descriptive queries, hybrid weights 0.7 keyword / 0.3 semantic | At 200K, 20K-tuned settings let other cities flood "backend engineers in Heredia" for neutral viewers: "2 of 3" terms matched without the city, the surname Heredia outscored the city, and min_max let a pure vector look-alike tie a full text match. Eval gained a neutral viewer, a cross-country viewer and a name search in hybrid mode: 49/49 locally |
| 2026-12-03 | `make cloud-eval`: golden + semantic checks against the CloudFront URL (`EVAL_SKIP_DB=1` skips the DB-sampled privacy part; RDS is private) | Same relevance checks on the 200K cloud data |
| 2026-12-03 | Frontend upload sets Content-Type explicitly (`cloud.sh web`) | On Windows the AWS CLI guessed `.js` as `text/plain` from the registry; browsers refuse module scripts with it, so the app rendered blank |
| 2026-12-03 | Measured in the cloud (200K users, m7i-flex.large + t3.medium.search): hybrid search cache miss ~460 ms OpenSearch time (cache hit ~5 ms); typeahead ~70–130 ms server, ~270 ms round trip from Costa Rica; seed 200K in 10 min | Hybrid cache-miss latency is the P8 tuning target (fewer k-NN candidates than 200, or warmer HNSW via more RAM) |
