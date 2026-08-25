# CESDH - Energy Systems Data Hub
#
# AGENTS.md promises `make up` to initialise the environment and `make test` to
# push a sample CSV through validation, ingestion and catalog verification.
# `make test` runs the stack-free unit suite (fast, CI-safe); the CSV round-trip
# is `make test-integration` because it needs a live stack.

COMPOSE  ?= docker compose
PYTHON   ?= python3
OLLAMA_MODEL ?= llama3.1:8b

.DEFAULT_GOAL := help
.PHONY: help up down restart logs ps health pull-model test test-unit test-integration clean

help: ## Show this help
	@grep -hE '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) \
		| awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

up: ## Build and start the full stack, then wait for the gateway
	@test -f .env || (echo "-> creating .env from .env.example"; cp .env.example .env)
	$(COMPOSE) up --build -d
	@echo "-> waiting for the gateway to report healthy..."
	@for i in $$(seq 1 60); do \
		curl -fsS http://localhost:8080/health >/dev/null 2>&1 && \
			{ echo "-> gateway is up"; break; }; \
		sleep 5; \
		if [ $$i -eq 60 ]; then echo "!! gateway did not come up in 5 min"; exit 1; fi; \
	done
	@$(MAKE) --no-print-directory health

down: ## Stop the stack (data survives: LakeFS/MinIO/Fuseki use bind mounts)
	$(COMPOSE) down

restart: down up ## Restart the stack

ps: ## Show container status
	$(COMPOSE) ps

logs: ## Tail gateway logs (override: make logs SVC=fuseki)
	$(COMPOSE) logs -f $(or $(SVC),gateway)

health: ## Print the endpoint map and the gateway health payload
	@echo "  gateway   http://localhost:8080   (docs at /docs)"
	@echo "  lakefs    http://localhost:8000"
	@echo "  minio     http://localhost:9000   (console 9001)"
	@echo "  fuseki    http://localhost:3030"
	@echo "  dashboard http://localhost:8501"
	@echo "  docs      http://localhost:8008"
	@curl -fsS http://localhost:8080/health || echo "  (gateway not responding)"
	@echo

pull-model: ## Pull the NL-to-SPARQL model into Ollama (needed for /search)
	docker exec dlm-ollama ollama pull $(OLLAMA_MODEL)

test: test-unit ## Run the default test suite (unit; no stack required)

test-unit: ## Run unit tests - no Docker stack needed
	$(PYTHON) -m pytest tests/unit/ -q

test-integration: ## Sample CSV -> validation -> ingestion -> catalog check (needs a live stack)
	$(PYTHON) -m pytest tests/integration/ -m integration -q

clean: ## Remove Python caches and build artifacts
	find . -type d -name __pycache__ -prune -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name .pytest_cache -prune -exec rm -rf {} + 2>/dev/null || true
