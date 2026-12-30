SHELL := /bin/bash
export PYTHONPATH := gateway:evals
COMPOSE := docker compose -f ops/compose.yml
PY := uv run --frozen

.PHONY: help setup start dev demo telemetry stop test lint eval eval-collect eval-tune eval-final check

help: ## Show the commands
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | sed -E 's/:.*## /\t/' | column -t -s $$'\t'

setup: ## Install the locked dependencies and the local model
	uv sync --frozen
	cd web && npm ci --ignore-scripts
	test -f .env || install -m 600 .env.example .env
	git config core.hooksPath .githooks
	ollama pull llama3.2:3b

start: telemetry ## Start all services, with telemetry
	OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4318 $(MAKE) dev

dev: ## Start the gateway and the web app, without telemetry
	@curl -sf http://127.0.0.1:11434/api/version > /dev/null || { echo "Start Ollama first: open -a Ollama"; exit 1; }
	@$(MAKE) run

demo: ## Start with four fake models: no key and no Ollama
	CROSSTOWN_SMALL_MODEL=fake CROSSTOWN_MEDIUM_MODEL=fake CROSSTOWN_LARGE_MODEL=fake CROSSTOWN_LOCAL_MODEL=fake \
	  CROSSTOWN_DB=demo.db CROSSTOWN_DEV=true $(MAKE) run

.PHONY: run
run:
	@! lsof -nP -iTCP:3000 -iTCP:8000 -sTCP:LISTEN || { echo "Port 3000 or 8000 is in use. Stop that program first."; exit 1; }
	cd web && npm run build
	@echo "Open http://localhost:3000"
	@trap 'kill 0' EXIT; $(PY) python -m crosstown.app & (cd web && npm start) & wait

telemetry: ## Start Tempo, Prometheus, and Grafana in Docker
	$(COMPOSE) up -d

stop: ## Stop the Docker services
	$(COMPOSE) down

test: ## Run all tests
	$(PY) pytest -q
	cd web && npm test

lint: ## Run the linter and the type checkers
	$(PY) ruff check
	$(PY) ruff format --check
	$(PY) pyright
	cd web && npm run typecheck

eval: eval-collect eval-tune ## Get and rate all answers, then show the thresholds

eval-collect:
	@trap 'kill $$(jobs -p)' EXIT; \
	  CROSSTOWN_MEDIUM_MODEL=groq/openai/gpt-oss-120b CROSSTOWN_DB=eval.db CROSSTOWN_FALLBACK=false PORT=8001 $(PY) python -m crosstown.app & \
	  until curl -sf http://127.0.0.1:8001/status > /dev/null; do sleep 1; done; \
	  $(PY) python evals/run.py collect
	$(PY) python evals/run.py judge

eval-tune: ## Show quality and cost for each threshold (tuning set)
	$(PY) python evals/run.py tune

eval-final: ## Run the final test one time
	$(PY) python evals/run.py final

check: lint test ## Release gate: stops if quality decreases too much
	$(PY) python evals/run.py check
