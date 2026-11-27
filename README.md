# Social People Search Engine

Personalized, explainable people search for a social platform: typeahead, filtered search, People You May Know, near-real-time indexing through an event pipeline. See [PLAN.md](PLAN.md) for the full design and progress.

## Quickstart (local)

Requirements: Docker (≈6 GB RAM for the VM), [uv](https://docs.astral.sh/uv/), Python 3.12 (`uv python install 3.12`).

```bash
uv sync          # dev environment for tests/lint
make up          # postgres, valkey, kafka, opensearch, api — waits until healthy
curl localhost:8000/ready
make lint test   # lint + unit tests
make test-integration
make help        # all targets
```

API docs: http://localhost:8000/docs · optional UIs: `make tools` (OpenSearch Dashboards :5601, Kafka UI :8080)
