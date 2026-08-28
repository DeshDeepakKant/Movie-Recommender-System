.DEFAULT_GOAL := help
.PHONY: help install up down migrate test test-web test-live lint lint-api lint-web format api-types eval-smoke eval

help: ## List available targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "%-10s %s\n", $$1, $$2}'

install: ## Install backend and frontend dependencies
	cd backend && uv sync
	cd frontend && npm ci

up: ## Start the local stack and wait until it is healthy
	docker compose up -d --build --wait

down: ## Stop the local stack (keeps the database volume)
	docker compose down

migrate: ## Apply database migrations
	docker compose run --rm --build api alembic upgrade head

test: ## Run backend tests
	cd backend && uv run pytest -q

test-web: ## Run frontend tests
	cd frontend && npm test

test-live: ## Call the real APIs with the keys in .env (costs a little)
	cd backend && uv run pytest -q -m live

lint: lint-api lint-web ## Check lint, formatting and types

lint-api:
	cd backend && uv run ruff check . ../evals && uv run ruff format --check . ../evals && uv run mypy app ../evals

lint-web:
	cd frontend && npm run lint

eval-smoke: ## Offline evals with canned model replies; fails below target (CI runs it)
	cd backend && PYTHONPATH=.. uv run python -m evals.run smoke

eval: ## Live evals with the Gemini key in .env (costs money); see evals/README.md
	cd backend && PYTHONPATH=.. uv run python -m evals.run full

api-types: ## Regenerate the frontend's types after an API change
	cd backend && uv run python -m app.openapi > ../frontend/openapi.json
	cd frontend && npm run api:types

format: ## Fix lint and formatting
	cd backend && uv run ruff check --fix . ../evals && uv run ruff format . ../evals
