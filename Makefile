.DEFAULT_GOAL := help
.PHONY: help install test lint format

help: ## List available targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "%-10s %s\n", $$1, $$2}'

install: ## Install backend dependencies
	cd backend && uv sync

test: ## Run backend tests
	cd backend && uv run pytest -q

lint: ## Check lint, formatting and types
	cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app

format: ## Fix lint and formatting
	cd backend && uv run ruff check --fix . && uv run ruff format .
