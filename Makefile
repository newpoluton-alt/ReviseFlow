SHELL := /bin/sh
PYTHON ?= python3

.DEFAULT_GOAL := help

.PHONY: help setup dev-install backend-install frontend-install up down build logs \
	ps api test lint format check compose-config tf-init tf-format tf-validate

help: ## Show available commands
	@awk 'BEGIN {FS = ":.*## "; printf "\nReviseFlow commands\n\n"} /^[a-zA-Z_-]+:.*## / {printf "  %-18s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

setup: ## Create .env from the safe local example if it does not exist
	@test -f .env || cp .env.example .env
	@echo "Local configuration is ready in .env"

dev-install: backend-install frontend-install ## Install local test and lint dependencies

backend-install: ## Create a Python virtual environment and install backend dev dependencies
	$(PYTHON) -m venv .venv
	.venv/bin/python -m pip install --upgrade pip
	.venv/bin/python -m pip install -e "./backend[dev]"

up: setup ## Build and start the local stack
	docker compose up --build -d
	@echo "UI: http://localhost:$${FRONTEND_PORT:-5173}"
	@echo "API docs: http://localhost:$${API_PORT:-8000}/docs"
	@echo "MinIO console: http://localhost:$${MINIO_CONSOLE_PORT:-9001}"

down: ## Stop the local stack without deleting data volumes
	docker compose down

build: ## Build application containers
	docker compose build

logs: ## Follow application logs
	docker compose logs --follow --tail=200

ps: ## Show local service status
	docker compose ps

api: ## Open an interactive shell in the backend container
	docker compose exec backend sh

frontend-install: ## Install locked frontend development dependencies
	npm --prefix frontend ci

test: ## Run backend and frontend tests (run make dev-install first)
	.venv/bin/pytest backend/tests
	npm --prefix frontend test

lint: ## Run the backend linter and frontend type/build checks
	.venv/bin/ruff check backend
	npm --prefix frontend run build

format: ## Format backend and Terraform sources
	.venv/bin/ruff format backend
	terraform -chdir=infra/terraform fmt -recursive

compose-config: ## Validate the resolved Docker Compose configuration
	docker compose config --quiet

tf-init: ## Initialize Terraform without configuring a remote backend
	terraform -chdir=infra/terraform init -backend=false

tf-format: ## Check Terraform formatting
	terraform -chdir=infra/terraform fmt -check -recursive

tf-validate: ## Validate Terraform configuration (run make tf-init first)
	terraform -chdir=infra/terraform validate

check: compose-config lint test tf-format ## Run the local quality gate
