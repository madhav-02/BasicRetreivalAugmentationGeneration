.PHONY: up down db logs scorecard traps check check-api check-web check-worker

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

# What the app has been doing. With ID=... only what belongs to that request, document or answer
logs:
	@docker compose logs --no-color --no-log-prefix api worker | (cd apps/api && uv run python -m app.logs "$(ID)")

# Checks that instructions hidden in documents aren't obeyed. Takes about half a minute.
traps:
	cd apps/api && uv run python -m app.evals.injection

# Score search and answers on your test questions, keeping a Mac awake until it is done.
# If it is interrupted, run it again to continue.
scorecard:
	cd apps/api && $$(command -v caffeinate >/dev/null && echo caffeinate -i) uv run python -m app.evals.scorecard

check: check-api check-web

check-api:
	cd apps/api && uv run ruff format --check . && uv run ruff check . && uv run mypy && uv run pytest -q

check-web:
	cd apps/web && npm run lint && npm run typecheck && npm test && npm run build

# Reads a PDF inside the running worker, where fonts and models differ from your machine
check-worker:
	docker compose cp apps/api/tests/fixtures/handbook.pdf worker:/tmp/handbook.pdf
	docker compose exec -T worker python -W ignore -m app.ingestion.reading /tmp/handbook.pdf \
		| grep -F "1 Leave > 1.1 Annual leave"
