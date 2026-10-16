.PHONY: setup up down migrate test lint eval load seed

setup:
	uv sync --locked
	cd apps/web && npm ci

up:
	docker compose up --build -d

down:
	docker compose down

migrate:
	uv run alembic -c apps/api/alembic.ini upgrade head

test:
	uv run --offline pytest

lint:
	uv run --offline ruff check .
	uv run --offline mypy
	cd apps/web && npm run lint && npm run typecheck

eval:
	uv run --offline python scripts/generate_synthetic_pii.py
	uv run --offline python scripts/eval_redaction.py
	@echo "Sentiment model evaluation is planned for Phase 3"

load:
	@echo "Load testing is planned for Phase 11"

seed:
	@echo "Sample dataset seeding is planned for Phase 12"
