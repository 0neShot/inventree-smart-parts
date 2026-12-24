COMPOSE := docker compose -f dev/compose.yml
VENV := .venv-dev

.PHONY: help up down logs reset test test-unit test-integration lint changelog

help: ## Show this help
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "%-18s %s\n", $$1, $$2}'

up: ## Start the local InvenTree at http://localhost:8000
	$(COMPOSE) up -d --wait server worker

down: ## Stop it, data is kept
	$(COMPOSE) --profile test down

logs: ## Follow the server log
	$(COMPOSE) logs -f server worker

reset: ## Delete the local InvenTree with all its data
	$(COMPOSE) --profile test down --volumes

test: test-unit test-integration ## Run all tests

test-unit: $(VENV) ## Fast tests without InvenTree, ARGS="-k name" to select
	$(VENV)/bin/pytest tests/unit $(ARGS)
	node --test tests/js/*.test.js

test-integration: ## Tests in a real InvenTree, INVENTREE_TAG=1.6.0 for another version
	$(COMPOSE) run --rm test $(ARGS)

lint: $(VENV) ## Same checks as in CI
	$(VENV)/bin/flake8 . --exclude $(VENV) --count --select=E9,F63,F7 --show-source --statistics
	$(VENV)/bin/black --check .
	$(VENV)/bin/towncrier build --draft --version check > /dev/null

changelog: $(VENV) ## Show the changelog entries of the next release
	$(VENV)/bin/towncrier build --draft --version next

$(VENV): requirements-dev.txt
	python3 -m venv $(VENV)
	$(VENV)/bin/pip install --quiet -r requirements-dev.txt
	@touch $(VENV)
