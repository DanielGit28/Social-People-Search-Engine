.DEFAULT_GOAL := help
COMPOSE := docker compose
USERS ?= 20000
SEED ?= 42
JOB := $(COMPOSE) run --rm --no-TTY seed
SERVICES_LOG ?=

.PHONY: help up down nuke logs ps tools build migrate seed redis-rebuild seed-stats replay eval bench test test-integration lint fmt typecheck trace web-build cloud-plan cloud-up cloud-deploy cloud-seed cloud-status cloud-eval cloud-logs cloud-down

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-18s\033[0m %s\n",$$1,$$2}'

up: ## Build and start the full local stack, waiting until healthy
	$(COMPOSE) up -d --build --wait

down: ## Stop the stack (keeps data volumes)
	$(COMPOSE) down

nuke: ## Stop the stack AND delete all local data volumes
	$(COMPOSE) down -v

tools: ## Start optional UIs: OpenSearch Dashboards :5601, Kafka UI :8080
	$(COMPOSE) --profile tools up -d

build: ## Build the backend image
	$(COMPOSE) build

logs: ## Tail logs (SERVICES_LOG="api indexer" to filter)
	$(COMPOSE) logs -f --tail=100 $(SERVICES_LOG)

ps: ## Show service status
	$(COMPOSE) ps

migrate: ## Apply database migrations (alembic upgrade head)
	$(JOB) alembic -c packages/core/alembic.ini upgrade head

seed: migrate ## Generate + load + bootstrap index/Redis: make seed USERS=20000 [SEED=42]
	$(JOB) python -m seed all --users $(USERS) --seed $(SEED) --out data/$(USERS)

redis-rebuild: ## Rebuild Redis graph state + persona PYMK from Postgres (Valkey isn't persisted locally)
	$(JOB) python -m seed bootstrap-redis
	$(JOB) python -m seed bootstrap-pymk

seed-stats: ## Print row counts, degree distribution, personas
	$(JOB) python -m seed stats

replay: ## Re-consume from offset 0 with a fresh group: make replay WORKER=indexer|graph-worker|signals-worker
	@test -n "$(WORKER)" || (echo "usage: make replay WORKER=indexer|graph-worker|signals-worker" && exit 1)
	$(COMPOSE) run --rm --no-deps -T $(WORKER) python -m workers $(WORKER) \
		--group replay-$(WORKER)-$$(date +%s) --exit-when-idle 8

eval: ## Golden relevance + privacy eval against the running API
	uv run python eval/run.py

bench: ## Quick local latency check vs SLOs (rate limit off during the run): make bench [N=3000]
	RATE_LIMIT_PER_MIN=0 $(COMPOSE) up -d --wait api
	uv run python eval/bench.py -n $(or $(N),3000); status=$$?; \
		$(COMPOSE) up -d --wait api >/dev/null 2>&1; exit $$status

web-build: ## Typecheck + production build of the frontend (frontend/dist, for S3)
	cd frontend && npm ci --no-audit --no-fund && npm run build

test: ## Unit tests
	uv run pytest

test-integration: ## Integration tests against the running stack
	uv run pytest -m integration

lint: ## Lint, format check, typecheck
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy

typecheck: ## mypy only
	uv run mypy

fmt: ## Auto-format and fix lint
	uv run ruff format .
	uv run ruff check . --fix

trace: ## Show every log line for one trace across services: make trace ID=<trace_id>
	@test -n "$(ID)" || (echo "usage: make trace ID=<trace_id>" && exit 1)
	@$(COMPOSE) logs --no-color --no-log-prefix 2>/dev/null | grep -F '"trace_id": "$(ID)"' \
		| python3 -c 'import sys,json; [print(l, end="") for l in sorted(sys.stdin, key=lambda l: json.loads(l).get("ts",""))]'

# --- AWS (P7). cloud-up / cloud-down create or destroy billable resources: ask first. -------
TF := terraform -chdir=infra/terraform/demo
CLOUD := bash infra/deploy/cloud.sh
CLOUD_USERS ?= 200000

cloud-plan: ## Show what `cloud-up` would create (no changes, no cost)
	$(TF) init -input=false -upgrade=false
	$(TF) plan -input=false -out=demo.tfplan

cloud-up: cloud-plan ## Create the AWS environment (~$4-6/day): ONLY with Daniel's explicit yes
	$(TF) apply -input=false demo.tfplan
	$(TF) output

cloud-deploy: ## Build + push the image, upload the frontend, (re)start the app host
	$(CLOUD) deploy

cloud-seed: ## Seed the cloud database: make cloud-seed [CLOUD_USERS=200000]
	$(CLOUD) seed $(CLOUD_USERS)

cloud-status: ## Containers + /ready on the host and through CloudFront
	$(CLOUD) status

cloud-eval: ## Golden relevance eval against the cloud API (privacy part needs the DB: skipped)
	API_URL="$$($(TF) output -raw url)" EVAL_SKIP_DB=1 uv run python eval/run.py

cloud-logs: ## Tail CloudWatch logs: make cloud-logs [S=indexer]
	$(CLOUD) logs $(S)

cloud-down: ## Destroy the AWS environment: ONLY with Daniel's explicit yes
	$(TF) destroy -input=false
