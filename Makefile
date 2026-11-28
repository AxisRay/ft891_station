.PHONY: help demo build-frontend test test-backend test-node test-frontend lint docker-build docker-up-demo docker-up-hardware

PYTHON ?= python3
COMPOSE ?= docker compose

help:
	@echo "FT-891 SDR Station - Common Engineering Targets"
	@echo "  make demo               Run locally in simulated DEMO mode (no hardware)"
	@echo "  make build-frontend     Build Vue 3 + TypeScript assets into static/ui/"
	@echo "  make test               Run all offline tests (Python + Node + Playwright)"
	@echo "  make test-backend       Run offline Python unit tests"
	@echo "  make test-node          Run offline Node.js JS unit tests"
	@echo "  make test-frontend      Run frontend format check, typecheck, build, and Playwright tests"
	@echo "  make lint               Check frontend formatting and TypeScript types"
	@echo "  make docker-build       Build Docker image (override ENABLE_SOAPYSDR=1 / ENABLE_MORSEFORMER=1)"
	@echo "  make docker-up-demo     Start containerized DEMO stack (no hardware)"
	@echo "  make docker-up-hardware Start containerized hardware stack (requires .env)"

build-frontend:
	cd frontend && npm ci && npm run build

demo:
	DEMO=1 SDR_DRIVER=$${SDR_DRIVER:-demo} DATA_DIR=$${DATA_DIR:-./data} uvicorn backend.app:app --host 127.0.0.1 --port 8787

test-backend:
	PYTHONDONTWRITEBYTECODE=1 $(PYTHON) -m unittest discover -s tests -p 'test_*.py' -v

test-node:
	@set -e; for f in tests/test_*.cjs; do echo "=== $$f ==="; node "$$f"; done

test-frontend:
	cd frontend && npm run format:check && npm run build && npm test

test: test-backend test-node test-frontend

lint:
	cd frontend && npm run format:check && npm run typecheck

docker-build:
	$(COMPOSE) build

docker-up-demo:
	DEMO=1 $(COMPOSE) up --build -d

docker-up-hardware:
	$(COMPOSE) -f compose.yaml -f compose.hardware.yaml up --build -d
