.PHONY: check check-api

check: check-api

check-api:
	cd apps/api && uv run ruff format --check . && uv run ruff check . && uv run mypy && uv run pytest -q
