# ═══════════════════════════════════════════════════════════════════════════════
# Macro Research Platform — Makefile
# Quick commands for development and production operations
# ═══════════════════════════════════════════════════════════════════════════════

.PHONY: help install dev data test test-backend test-torch test-e2e test-network test-frontend test-live lint verify-feeds export clean start stop restart logs backup update shell db status ps rebuild

# ═══════════════════════════════════════════════════════════════════════════════
# Development Commands (Local)
# ═══════════════════════════════════════════════════════════════════════════════

help:
	@echo "Macro Research Platform - Available Commands:"
	@echo ""
	@echo "Development (Local):"
	@echo "  make install      - Install Python and frontend dependencies"
	@echo "  make dev          - Start FastAPI (:8000) + Vite (:5173) dev servers"
	@echo "  make test         - Run full offline suite (backend, torch group, frontend)"
	@echo "  make lint         - Run frontend TypeScript + zero-warning ESLint + pyflakes"
	@echo "  make verify-feeds - Probe all 14 live official public macro/rates/vol feeds"
	@echo "  make test-network - Run live-data / Docker LEAN tests (slow)"
	@echo "  make test-live    - Run integration checks against a backend on :8000"
	@echo "  make clean        - Clean cache and temp files"
	@echo ""
	@echo "Production (Docker):"
	@echo "  make start        - Start platform (docker-compose up)"
	@echo "  make stop         - Stop platform (docker-compose down)"
	@echo "  make restart      - Restart API service"
	@echo "  make logs         - View live API logs"
	@echo "  make backup       - Backup SQLite databases safely"
	@echo "  make shell        - Access API container shell"
	@echo "  make db           - Open SQLite database shell"
	@echo "  make status       - Check platform health"
	@echo "  make ps           - List running containers"
	@echo "  make rebuild      - Rebuild production containers"
	@echo ""

# The project environment: ../.venv (repository root) or .venv here, else python3 on PATH. Every pytest target
# runs through $(PYTHON) after scripts/check_test_env.py, so a stray `pytest` from another Python can't run the
# suite with missing packages. Override with `make test-backend PYTHON=/path/to/python`.
PYTHON ?= $(firstword $(wildcard ../.venv/bin/python .venv/bin/python) python3)
PYTEST = $(PYTHON) -m pytest

# Install dependencies
install:
	$(PYTHON) -m pip install -r requirements.txt
	@echo "Dependencies installed. Copy .env.example to .env and add your FRED_API_KEY"

# Generate sample data
data:
	python scripts/generate_sample_data.py
	@echo "Sample data generated in data/raw/"

# Run tests
#
# The backend suite runs in two processes. torch ships libiomp5.dylib and LightGBM resolves
# Homebrew's libomp.dylib; both export the same OpenMP symbols and dyld binds them by flat
# lookup, so fitting a LightGBM model after torch is loaded segfaults the interpreter — at a
# test that looks unrelated and moves between runs. api/tests/conftest.py fails the run with
# an explanation if one process ever collects both.
TORCH_TESTS = api/tests/test_advanced_autonomous.py \
              api/tests/test_autonomous_application.py \
              api/tests/test_institutional_pipeline.py \
              api/tests/test_institutional_components.py \
              api/tests/test_deep_compact.py \
              api/tests/test_ml_nn_upgrades_torch.py

test-backend:
	$(PYTHON) scripts/check_test_env.py offline
	MACRO_TEST_OFFLINE=1 $(PYTEST) api/tests --ignore=api/tests/integration $(addprefix --ignore=,$(TORCH_TESTS))

test-torch:
	$(PYTHON) scripts/check_test_env.py torch
	MACRO_TEST_OFFLINE=1 MACRO_TEST_TORCH=1 $(PYTEST) $(TORCH_TESTS)

# Browser smoke tests against an isolated copy (its own ports, database and generated password; never the live app).
# The whole suite is ~90 screens and takes a long time; AREA=markets|trading|dashboard runs one part
# (e.g. `make test-e2e AREA=trading`). E2E_AUDIT=1 also records console errors and 4xx/5xx answers (frontend/e2e/.audit).
test-e2e:
	cd frontend && npm run -s e2e$(if $(AREA),:$(AREA),)

# Tests marked `network`: live Yahoo / FRED / SEC reads and real LEAN runs in Docker (slow; minutes each).
test-network:
	$(PYTHON) scripts/check_test_env.py network
	$(PYTEST) api/tests --ignore=api/tests/integration $(addprefix --ignore=,$(TORCH_TESTS)) -m network

test-frontend:
	cd frontend && npx vitest run

# Everything that runs offline. api/tests/integration and tests/ both need the API on :8000.
test: test-backend test-torch test-frontend

# Live checks against a running backend (start it first: uvicorn api.main:socket_app)
test-live:
	$(PYTHON) scripts/check_test_env.py live
	$(PYTEST) api/tests/integration tests/ -v

# Start local FastAPI (:8000) + Vite (:5173) workstation
dev:
	$(PYTHON) scripts/dev_local.py --restart

# Zero-warning static quality gates
lint:
	MACRO_TEST_OFFLINE=1 $(PYTEST) api/tests/test_pyflakes_gate.py -q
	cd frontend && npx tsc --noEmit -p . && npm run lint

# Probe all 14 official public institutional feeds live
verify-feeds:
	$(PYTHON) scripts/verify_live_official_feeds.py

# Export data to files
export:
	@echo "Export functionality available in dashboard"

# Clean cache and temp files
clean:
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete 2>/dev/null || true
	@echo "Cache cleaned"

# ═══════════════════════════════════════════════════════════════════════════════
# Production Commands (Docker)
# ═══════════════════════════════════════════════════════════════════════════════

# Start the platform
start:
	@./scripts/start.sh

# Stop the platform
stop:
	@./scripts/stop.sh

# Restart API service only
restart:
	@docker-compose restart api
	@echo "API service restarted"

# View live logs
logs:
	@docker-compose logs -f api

# Backup database and reports
backup:
	@./scripts/backup.sh

# Update to latest version
update:
	@./scripts/update.sh

# Open shell in API container
shell:
	@docker exec -it macro-api bash

# Open SQLite database shell
db:
	@docker exec -it macro-api sqlite3 /app/data/macro_terminal.db

# Check platform status
status:
	@echo "Platform Status"
	@echo "═══════════════════════════════════════════════"
	@docker-compose ps
	@echo ""
	@echo "Health Check:"
	@curl -s http://localhost:8000/health 2>/dev/null | python3 -m json.tool || echo "API not responding"

# List running containers
ps:
	@docker-compose ps

# Rebuild containers
rebuild:
	@docker-compose build --no-cache api scheduler
	@docker-compose up -d
	@echo "Containers rebuilt"
