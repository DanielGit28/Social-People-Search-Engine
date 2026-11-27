# Social People Search Engine

Personalized, explainable people search for a social platform: typeahead, filtered search, People You May Know, near-real-time indexing through an event pipeline. See [PLAN.md](PLAN.md) for the full design and progress.

## Quickstart (local)

Requirements: Docker (≈6 GB RAM for the VM), [uv](https://docs.astral.sh/uv/), Python 3.12 (`uv python install 3.12`).

```bash
uv sync          # dev environment for tests/lint
make up          # postgres, valkey, kafka, opensearch, api — waits until healthy
curl localhost:8000/ready
make seed USERS=20000   # migrate + generate + COPY-load + bootstrap OpenSearch & Redis (~15 s)
make lint test   # lint + unit tests
make test-integration
make help        # all targets
```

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
