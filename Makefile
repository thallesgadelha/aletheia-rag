.DEFAULT_GOAL := help
.PHONY: help up down deps migrate dev worker lint fmt types test test-integration check corpus golden-set ingest-corpus embed-corpus benchmark eval-answers eval-gate reprocess-stale web-dev openapi

help: ## List targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

up: ## Run the whole stack in Docker
	docker compose up -d --build

down: ## Stop the stack (keeps data)
	docker compose down

deps: ## Run only postgres, redis and rabbitmq
	docker compose up -d --wait postgres redis rabbitmq

migrate: ## Apply database migrations from the host
	uv run alembic upgrade head

dev: ## API with auto-reload on the host
	uv run uvicorn aletheia.main:create_app --factory --reload --port 8000

worker: ## Ingestion worker on the host
	uv run python -m aletheia.worker

lint: ## Ruff lint + format check
	uv run ruff check .
	uv run ruff format --check .

fmt: ## Auto-fix lint and format
	uv run ruff check --fix .
	uv run ruff format .

types: ## mypy (strict)
	uv run mypy

test: ## Unit tests
	uv run pytest

test-integration: deps ## Integration tests against real services
	uv run pytest -m integration

check: lint types test ## Everything CI runs on every push

corpus: ## Fetch the pinned evaluation corpus into data/
	uv run python scripts/fetch_corpus.py

ingest-corpus: ## Load the evaluation corpus into the "acme" demo tenant (idempotent)
	uv run python scripts/ingest_corpus.py

embed-corpus: ## Backfill embeddings for MODEL (default bge-small-en-v1.5) and build its indexes
	uv run python scripts/embed_corpus.py --model $(or $(MODEL),bge-small-en-v1.5)

benchmark: ## Retrieval benchmark over the golden set; regenerates BENCHMARKS.md
	uv run python scripts/benchmark_retrieval.py --models $(or $(MODELS),bge-small-en-v1.5)

eval-answers: ## Answer evaluation + red team (PROVIDER=extractive|ollama); regenerates BENCHMARKS.md
	uv run python scripts/evaluate_answers.py --provider $(or $(PROVIDER),extractive)

eval-gate: ## Answer evaluation that fails on a threshold breach (evaluations/answer_thresholds.toml)
	uv run python scripts/evaluate_answers.py --provider $(or $(PROVIDER),extractive) --gate

reprocess-stale: ## Queue documents processed by an older parser/chunker version (ADR-0014)
	uv run python scripts/reprocess_stale.py

web-dev: ## Front-end dev server on :5173 (proxies /v1 to the API on :8000)
	npm --prefix web run dev

openapi: ## Regenerate web/openapi.json and the TypeScript API types
	uv run python -c "import json; from aletheia.core.config import Settings; from aletheia.main import create_app; print(json.dumps(create_app(Settings()).openapi(), indent=1))" > web/openapi.json
	npm --prefix web run gen:api

golden-set: ## Validate the golden set (strict) and check sources against the corpus
	uv run python scripts/validate_golden_set.py --strict --check-sources
