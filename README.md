# Social People Search Engine

A sample people-search engine for a social network, built end to end as an open-source
project and shown in a demo at EulerPhi.

It answers one question well: **"who is this person I'm looking for?"**. The answer is
personalized: the same query gives different people a different #1, because results are
ranked by your network as well as by text. Every result says *why* it's there.

**Live demo:** https://dpgv24o47znwt.cloudfront.net (200,000 synthetic users on AWS).
There's no login. Pick a persona under **Viewing as**, then search.

---

## What it does

| Feature | What you see |
|---|---|
| **Personalized typeahead** | Results as you type (`mar` → María…), ranked by 1st/2nd-degree connections, mutual friends, same company/school/city. Accent- and typo-tolerant |
| **Search with filters** | Full results with company / school / city facets and pagination |
| **Semantic search** | "backend engineers in Heredia" finds people *described* by the query: keyword (BM25) and meaning (vector k-NN) combined. Plain keyword search finds nobody for it |
| **People You May Know** | Friends-of-friends ranked by mutual connections and shared context; updates within seconds of a new connection |
| **Privacy** | Private profiles are visible only to 1st-degree connections; blocks hide both people from each other on the very next request |
| **Near-real-time indexing** | A profile edit is searchable in ~1–2 s, through a transactional outbox and Kafka |
| **Explainability** | A Debug panel shows server timings and the score breakdown of every result; a live pipeline feed shows events flowing |

### Try it (on the live demo or locally)

1. **Same name, different person.** Type `maria` as each persona. Ana sees her colleague at Kodama Labs, Sofía a María in Medellín, Nicolás (no connections) one who shares his company and city.
2. **Semantic search.** Search `backend engineers in Heredia`. Toggle **Semantic / Keyword** above the results: keyword finds 0, semantic finds the right people.
3. **Why this result?** Open **Debug** to see timings (query embedding, Redis, OpenSearch, re-rank) and each result's score breakdown.
4. **The write pipeline.** Open **Pipeline**, then **Connect** with someone from *People you may know*: the connection event flows through Kafka, and the suggestions refresh.
5. **Edit your profile.** Open your own profile, change your headline, and search for it: it's indexed in about a second.

---

## Architecture

```mermaid
flowchart LR
  UI[React app] -->|/v1| API[FastAPI]
  API -->|writes + outbox row, one transaction| PG[(PostgreSQL<br/>source of truth)]
  API -->|search / typeahead| OS[(OpenSearch<br/>BM25 + k-NN)]
  API -->|graph, caches, PYMK| R[(Valkey / Redis)]
  PG -->|outbox| RELAY[outbox-relay]
  RELAY --> K[[Kafka]]
  K --> IDX[indexer<br/>+ embeddings] --> OS
  K --> GW[graph-worker] --> R
  API -->|click / impression events| K
  K --> SIG[signals-worker] --> R
```

**Reads** go to OpenSearch for retrieval (top 200 candidates, with privacy and blocks applied
as filters inside the query) and to Redis for the viewer's social context. The API then
re-ranks the candidates in Python, so ranking is a pure, unit-tested function.

**Writes** go to Postgres only. The same transaction writes an *outbox* row, and a relay
publishes it to Kafka. Workers then update the search index (`indexer`), the graph in
Redis (`graph-worker`, which also recomputes PYMK), and popularity signals
(`signals-worker`). No dual writes; every consumer is idempotent (external versioning in
OpenSearch, set operations in Redis), so replaying a topic from offset 0 changes nothing.

### How ranking works

1. **Retrieve.** OpenSearch returns up to 200 candidates. Typeahead and keyword search use BM25 over names (accent folding, edge n-grams, fuzziness). Semantic mode runs a `hybrid` query: the same filters on a per-term keyword query *and* a k-NN query over profile embeddings, with scores normalized (min-max) and combined 0.7 / 0.3.
2. **Re-rank.** For each candidate: `text relevance + 1st/2nd degree + log(mutual connections) + same company/school/city + popularity`. Social boosts only apply to candidates whose text score is close to the best match, so a close friend named *Mario* never outranks an actual *María*.
3. **Explain.** Each result carries human-readable reasons ("12 mutual connections", "Also at Andes Analytics").

Embeddings come from a small multilingual model (`potion-multilingual-128M`, 256 dims) that runs on CPU inside the containers: about 23K profiles/s at index time and about 1 ms per query, so there's no GPU and no external API.

### AWS architecture

![AWS architecture, generated with Archify](docs/architecture.svg)

Generated with [Archify](https://github.com/tt-a1i/archify) from [docs/architecture.archify.json](docs/architecture.archify.json). For the interactive version (hover any component for an explanation, export as PNG), download and open [docs/architecture.html](docs/architecture.html) in a browser. To regenerate it: `node <archify>/archify/bin/archify.mjs finalize architecture docs/architecture.archify.json docs/architecture.html --quality showcase`.

The same deployment as a Mermaid diagram:

```mermaid
flowchart LR
  U((User)) -->|HTTPS| CF[CloudFront]
  CF -->|static files, OAC| S3[(S3: React build)]
  CF -->|/v1/*, /health, /ready<br/>no caching| EC2
  subgraph VPC
    subgraph Public subnet
      EC2["EC2 m7i-flex.large (Docker)<br/>api · outbox-relay · indexer<br/>graph-worker · signals-worker · Kafka"]
    end
    subgraph Private subnets
      RDS[(RDS PostgreSQL 16)]
      EC[(ElastiCache Valkey)]
      AOS[(OpenSearch Service)]
    end
    EC2 --> RDS & EC & AOS
  end
  EC2 -.->|pull images| ECR[ECR]
  EC2 -.->|logs, metrics| CW[CloudWatch]
  EC2 -.->|.env at deploy| SSM[SSM Parameter Store]
```

- **CloudFront** serves the frontend from a private S3 bucket and forwards the API paths to the app host. The host's security group accepts port 80 **only from CloudFront** (the AWS-managed origin-facing prefix list).
- **One EC2 host** runs the API and workers in Docker Compose, plus a single-broker **Kafka** on its own EBS volume. (Amazon MSK isn't available on the AWS Free plan; in production this would be MSK across 3 AZs.)
- **Managed data stores** live in private subnets and accept connections only from the app host: RDS PostgreSQL, ElastiCache Valkey, and an encrypted OpenSearch VPC domain.
- **No NAT gateway, no SSH.** The host reaches AWS APIs through its public IP. Deploys and one-off jobs run through **SSM Run Command**; connection strings (including the generated DB password) live in **SSM Parameter Store** and are written to the host's `.env` at deploy time.
- **Observability:** every container logs JSON to CloudWatch Logs. Metric filters turn API request logs into latency (p50/p95/p99) and 5xx metrics. A dashboard shows those, CPU across all tiers, OpenSearch latency, and indexing freshness; an alarm fires on 5xx. A monthly AWS Budget sends email alerts.
- **Everything is Terraform** (`infra/terraform/demo`), one file per concern, tagged, and removable with one command.

---

## Measured

| | Result |
|---|---|
| Typeahead, server side (cloud, 200K users) | ~70–130 ms; ~270 ms round trip from Central America to us-east-1 |
| Search, server side (local, 20K users) | p95 124 ms; cached repeats ~5 ms |
| Semantic search, cache miss (cloud, 200K) | ~460 ms in OpenSearch (tuning target below) |
| Profile edit → searchable | ~1–1.8 s |
| Seeding 200K users with their connection graph (cloud) | ~10 min |
| Relevance + privacy eval (`make eval`) | 49 / 49 locally; 14 / 14 relevance checks against the cloud |

---

## Run it locally

Requirements: Docker (about 6 GB RAM for the VM), [uv](https://docs.astral.sh/uv/), and Python 3.12 (`uv python install 3.12`). Node 24 only if you build the frontend outside Docker.

```bash
uv sync                    # dev environment for tests and lint
make up                    # postgres, valkey, kafka, opensearch, api, workers, frontend; waits until healthy
make seed USERS=20000      # migrate, generate, load, build the index, Redis and PYMK (~1 min)
open http://localhost:5173 # the app (API docs: http://localhost:8000/docs)
```

Valkey isn't persisted locally (it only holds data derived from Postgres). After a Docker restart, run `make redis-rebuild`.

### With curl

There's no login: the `X-Viewer-Id` header says **who is asking**. Personas are users 1–5 (`GET /v1/demo/personas`).

```bash
curl -s 'localhost:8000/v1/typeahead?q=maria' -H 'X-Viewer-Id: 1'          # Ana's María
curl -s 'localhost:8000/v1/typeahead?q=maria' -H 'X-Viewer-Id: 3'          # Sofía's: a different one
curl -s 'localhost:8000/v1/typeahead?q=maria&debug=1' -H 'X-Viewer-Id: 3'  # + timings and score breakdown
curl -s 'localhost:8000/v1/search?q=backend%20engineers%20in%20Heredia&mode=hybrid' -H 'X-Viewer-Id: 3'
curl -s 'localhost:8000/v1/users/1/pymk' -H 'X-Viewer-Id: 1'               # People You May Know

# Edit a profile and follow one trace id across 4 services
curl -X PATCH localhost:8000/v1/users/1 -H 'X-Viewer-Id: 1' -H 'X-Request-ID: demo-edit-001' \
     -H 'content-type: application/json' -d '{"headline": "Building search at Kodama Labs"}'
make trace ID=demo-edit-001       # api -> outbox-relay -> graph-worker -> indexer
make replay WORKER=indexer        # re-consume from offset 0: changes nothing (idempotent)
```

### Tests and quality

```bash
make lint test           # ruff, mypy, unit tests
make test-integration    # against the running stack
make eval                # golden relevance + privacy checks
make bench               # quick latency check
make help                # every target
```

---

## Deploy to AWS

Requirements: the AWS CLI with credentials (a non-root admin identity is best), Terraform ≥ 1.6, and Docker. The setup works on the AWS **Free plan**, which only allows free-tier-eligible EC2 types; it uses `m7i-flex.large`.

```bash
# optional: budget alert email (keep this file out of git; *.tfvars is ignored)
echo 'alert_email = "you@example.com"' > infra/terraform/demo/terraform.tfvars
# first deploy on an account that never had OpenSearch:
echo 'create_opensearch_slr = true' >> infra/terraform/demo/terraform.tfvars

make cloud-plan      # what will be created (free, changes nothing)
make cloud-up        # create the environment (~25 min, mostly OpenSearch)
make cloud-deploy    # build + push the image, upload the frontend, start the host
make cloud-seed      # 200,000 users (~10 min)
make cloud-status    # containers + /ready, on the host and through CloudFront
make cloud-eval      # relevance checks against the cloud URL
make cloud-logs S=indexer
make cloud-down      # destroy everything
```

`cloud-up` prints the CloudFront URL and the CloudWatch dashboard link. Terraform state is local (`infra/terraform/demo/terraform.tfstate`); keep it, because `cloud-down` needs it.

**Cost:** about $5.7/day while running (EC2 ~$2.55, OpenSearch t3.medium ~$1.80, ElastiCache ~$0.80, RDS ~$0.45, the rest cents).

---

## Repository layout

```
packages/core/     shared library: config, schema + migrations, events, ranking, PYMK, search queries, embeddings
services/api/      FastAPI app: search, typeahead, profiles, writes, PYMK, signals, debug feed
services/workers/  outbox-relay, indexer, graph-worker, signals-worker (one consumer runtime)
seed/              deterministic synthetic data (200K users, personas, name collisions) and bootstrap jobs
frontend/          React + TypeScript + Tailwind demo app
eval/              golden relevance cases, privacy checks, latency bench
infra/terraform/   demo/ (the AWS environment) and smoke/ (a Free-plan capability check)
infra/deploy/      deploy scripts (local + on the host, via SSM)
tests/             unit and integration tests
```

## Design decisions worth knowing

- **Postgres is the source of truth**; OpenSearch and Redis are derived and can be rebuilt from it (`seed bootstrap-index`, `seed bootstrap-redis`).
- **Transactional outbox** instead of writing to Kafka from the API: a write is never lost between the database and the event.
- **Re-rank in the API, not in OpenSearch scripts:** the social graph lives in Redis, and a pure Python ranking function is easy to test and explain.
- **Privacy is a filter inside the query**, on both the keyword and the k-NN side, so a private profile can never leak through pagination or post-filtering.
- **Caches are keyed by an index generation**, so an edit invalidates cached results right away instead of after a TTL.
- **Static embedding model on CPU:** about 400× faster to index than a small transformer, at some cost in semantic depth. It sits behind an `Embedder` interface, so a transformer or Amazon Bedrock model can replace it.

## Limitations and next steps

- **Observability polish:** consumer-lag metrics, DLQ dashboards, and explicit degraded modes (e.g. Redis down → text-only ranking) with tests.
- **Load testing:** a k6 mix (70% typeahead, 25% search, 5% PYMK) to find maximum sustainable throughput, and tuning semantic cache-miss latency (fewer k-NN candidates, more OpenSearch memory).
- **Semantic depth:** the static model doesn't know abbreviations like "ML", and treats a city as a hint rather than a requirement. A query parser for locations, a synonym list, or a transformer model would help.
- **Production shape:** MSK across 3 AZs, multi-AZ RDS and OpenSearch, autoscaled API containers (ECS), and real authentication instead of the `X-Viewer-Id` header.

## License

[MIT](LICENSE)
