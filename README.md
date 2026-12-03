# Social People Search Engine

Personalized, explainable people search for a social platform: typeahead, filtered search, People You May Know, near-real-time indexing through an event pipeline. See [PLAN.md](PLAN.md) for the full design and progress.

## Quickstart (local)

Requirements: Docker (≈6 GB RAM for the VM), [uv](https://docs.astral.sh/uv/), Python 3.12 (`uv python install 3.12`).

```bash
uv sync          # dev environment for tests/lint
make up          # postgres, valkey, kafka, opensearch, api, workers, frontend — waits until healthy
curl localhost:8000/ready
make seed USERS=20000   # migrate + generate + COPY-load + bootstrap OpenSearch, Redis, persona PYMK (~30 s)
open http://localhost:5173   # the app: "view as" a persona, search, PYMK, Pipeline + Debug panels
make lint test   # lint + unit tests
make test-integration
make help        # all targets
```

Valkey isn't persisted locally (it only holds state derived from Postgres). After Docker restarts, run `make redis-rebuild`.

### Try search

There is no login in the demo: the `X-Viewer-Id` header says **who is asking** ("view as").
Results are personalized for that viewer, and private profiles only show to their connections.
Personas are users 1-5; list them with `GET /v1/demo/personas`.

```bash
curl -s localhost:8000/v1/demo/personas                                    # viewer ids
curl -s 'localhost:8000/v1/typeahead?q=maria' -H 'X-Viewer-Id: 1'          # ana's María #1
curl -s 'localhost:8000/v1/typeahead?q=maria' -H 'X-Viewer-Id: 3'          # sofia's: a different one
curl -s 'localhost:8000/v1/typeahead?q=maria&debug=1' -H 'X-Viewer-Id: 3'  # + timings, score breakdown
curl -s 'localhost:8000/v1/search?q=backend%20engineer&city_id=2' -H 'X-Viewer-Id: 1'
curl -s 'localhost:8000/v1/search?q=backend%20engineers%20in%20Heredia&mode=hybrid' -H 'X-Viewer-Id: 3'  # semantic (BM25 + k-NN)
curl -s localhost:8000/v1/users/6 -H 'X-Viewer-Id: 1'                      # a profile, as ana sees it
make eval    # golden relevance + privacy checks
make bench   # quick latency check vs the SLOs
```

Interactive docs for every endpoint: http://localhost:8000/docs

### Try the write pipeline

```bash
# Edit ana.backend (id 1) as herself; follow one trace id through 4 services.
curl -X PATCH localhost:8000/v1/users/1 -H 'X-Viewer-Id: 1' -H 'X-Request-ID: demo-edit-001' \
     -H 'content-type: application/json' -d '{"headline": "Building search at Kodama Labs"}'
make trace ID=demo-edit-001     # api -> outbox-relay -> graph-worker -> indexer
make replay WORKER=indexer      # re-consume from offset 0: changes nothing (idempotent)
```

API docs: http://localhost:8000/docs · optional UIs: `make tools` (OpenSearch Dashboards :5601, Kafka UI :8080)

## Diagrams (Archify)

Architecture diagrams are generated with [Archify](https://github.com/tt-a1i/archify), installed as project-local Claude Code skills (not committed):

```bash
npx -y skills@latest add https://archify.si --skill archify --skill archify-pr --agent claude-code --copy --yes
node .claude/skills/archify/bin/archify.mjs doctor
```
