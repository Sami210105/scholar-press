# Makefile for Research Paper Analyser
# Usage: make help

.PHONY: help install dev test clean docker-up docker-down docker-logs

# Default target
help:
	@echo "Research Paper Analyser - Development Commands"
	@echo ""
	@echo "Setup:"
	@echo "  make install      Install Python dependencies"
	@echo "  make install-dev  Install with development dependencies"
	@echo ""
	@echo "Development:"
	@echo "  make run-backend  Run FastAPI backend (requires Redis, Qdrant, Postgres, MinIO)"
	@echo "  make run-worker   Run Celery worker"
	@echo "  make run-frontend Run Vite dev server for frontend"
	@echo ""
	@echo "Docker:"
	@echo "  make docker-up    Start all services (Postgres, Redis, Qdrant, MinIO)"
	@echo "  make docker-down  Stop all services"
	@echo "  make docker-logs  View service logs"
	@echo ""
	@echo "Testing:"
	@echo "  make test         Run backend tests"
	@echo "  make test-import  Verify all imports work"
	@echo ""
	@echo "Maintenance:"
	@echo "  make clean        Remove Python cache files and build artifacts"
	@echo "  make lint         Run code quality checks"

# Installation
install:
	pip install -e .

install-dev:
	pip install -e ".[dev]"

# Development
run-backend:
	cd backend && uvicorn main:app --reload --host 0.0.0.0 --port 8000

run-worker:
	cd backend && python -m celery -A cache.redis_cache.celery_app worker --loglevel=info --pool=solo

run-frontend:
	cd frontend && npm run dev

# Docker
docker-up:
	docker compose up -d postgres redis qdrant minio

docker-down:
	docker compose down

docker-logs:
	docker compose logs -f

docker-build:
	docker compose build

docker-rebuild:
	docker compose down && docker compose build --no-cache && docker compose up -d

# Testing
test:
	cd backend && python -m pytest tests/ -v

test-import:
	cd backend && python -c "from main import app; print('All imports OK!')"

# Maintenance
clean:
	find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete 2>/dev/null || true
	find . -type f -name "*.pyo" -delete 2>/dev/null || true
	find . -type d -name ".pytest_cache" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name "*.egg-info" -exec rm -rf {} + 2>/dev/null || true

lint:
	cd backend && python -m flake8 . --exclude=__pycache__,.venv --max-line-length=120
	cd backend && python -m mypy . --ignore-missing-imports