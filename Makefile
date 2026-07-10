.DEFAULT_GOAL := help
.PHONY: help install up down migrate test test-live lint format

help: ## List available targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "%-10s %s\n", $$1, $$2}'

install: ## Install backend dependencies
	cd backend && uv sync

up: ## Start the local stack and wait until it is healthy
	docker compose up -d --build --wait

down: ## Stop the local stack (keeps the database volume)
	docker compose down

migrate: ## Apply database migrations
	docker compose run --rm --build api alembic upgrade head

test: ## Run backend tests
	cd backend && uv run pytest -q

test-live: ## Call the real APIs with the keys in .env (costs a little)
	cd backend && uv run pytest -q -m live

lint: ## Check lint, formatting and types
	cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app

format: ## Fix lint and formatting
	cd backend && uv run ruff check --fix . && uv run ruff format .
