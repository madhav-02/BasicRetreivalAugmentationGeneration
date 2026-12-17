.PHONY: check check-api check-web

check: check-api check-web

check-api:
	cd apps/api && uv run ruff format --check . && uv run ruff check . && uv run mypy && uv run pytest -q

check-web:
	cd apps/web && npm run lint && npm run typecheck && npm run build
