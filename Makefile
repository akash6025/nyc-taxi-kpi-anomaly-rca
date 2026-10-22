.PHONY: help setup lint test ingest docker-up docker-down download-check

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-20s\033[0m %s\n", $$1, $$2}'

setup: ## Create venv and install requirements
	python -m venv .venv
	.venv\Scripts\pip install -r requirements.txt

lint: ## Run ruff linter and formatter check
	ruff check src/ tests/
	ruff format --check src/ tests/

format: ## Auto-format code with ruff
	ruff check --fix src/ tests/
	ruff format src/ tests/

test: ## Run pytest
	pytest tests/ -v

download-check: ## List data URLs and check availability (no download)
	python src/pipeline/download.py --check-only

download: ## Download all monthly parquet files
	python src/pipeline/download.py

ingest: ## Run ingestion pipeline for all months
	python src/pipeline/run_ingestion.py

ingest-month: ## Ingest a single month, e.g. make ingest-month MONTH=2024-01
	python src/pipeline/run_ingestion.py --month $(MONTH)

docker-up: ## Start Postgres (and later MLflow, API) via Docker Compose
	docker compose up -d

docker-down: ## Stop all containers
	docker compose down
