.PHONY: up down db check check-api check-web

# Build and start everything, and wait until it is healthy
up:
	mkdir -p data/uploads
	docker compose up --build --detach --wait db api worker web

# Stop everything; your data is kept
down:
	docker compose down

# Only the database, which the API tests need
db:
	docker compose up --detach --wait db

check: check-api check-web

check-api:
	cd apps/api && uv run ruff format --check . && uv run ruff check . && uv run mypy && uv run pytest -q

check-web:
	cd apps/web && npm run lint && npm run typecheck && npm run build
