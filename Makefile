.PHONY: up down db backup restore logs scorecard final-check traps check audit e2e check-api check-web check-worker

# This computer's time zone, such as Asia/Kolkata, since containers don't know it
LOCAL_TZ = "$${TZ:-$$(readlink /etc/localtime | sed 's|.*zoneinfo/||')}"

# Build and start everything, and wait until it is healthy
up:
	mkdir -p data/uploads data/evals data/backups
	TZ=$(LOCAL_TZ) docker compose up --build --detach --wait db api worker web backup

# Stop everything; your data is kept
down:
	docker compose down

# Only the database, which the API tests need
db:
	docker compose up --detach --wait db

# Copy the database and your files to data/backups now, as well as every night
backup:
	docker compose exec backup bash /backup.sh

# Replace what is in the app with a backup: make restore BACKUP=2026-12-25-030000
# Without BACKUP it only lists them. The app is started again even if restoring fails.
RESTORE = docker compose --progress quiet run --rm restore
restore:
	@mkdir -p data/uploads data/evals data/backups
ifndef BACKUP
	@echo "Choose a backup, then run: make restore BACKUP=..."
	@$(RESTORE) list
else
	@$(RESTORE) confirm "$(BACKUP)"
	docker compose stop web api worker backup
	@# Plain "make", because lines with the usual variable for it run even in a dry run (make -n).
	@$(RESTORE) now "$(BACKUP)"; result=$$?; make up && exit $$result
endif

# What the app has been doing. With ID=... only what belongs to that request, document or answer
logs:
	@docker compose logs --no-color --no-log-prefix api worker \
		| docker compose --progress quiet run --rm --no-deps -T -e TZ=$(LOCAL_TZ) api python -m app.logs "$(ID)"

# Checks that instructions hidden in documents aren't obeyed. Takes about half a minute.
traps:
	cd apps/api && uv run python -m app.evals.injection

# Score search and answers on your test questions, keeping a Mac awake until it is done.
# If it is interrupted, run it again to continue.
scorecard:
	cd apps/api && $$(command -v caffeinate >/dev/null && echo caffeinate -i) uv run python -m app.evals.scorecard

# The same for the questions set aside. Only once tuning is finished, or they lose their value.
final-check:
	cd apps/api && uv run python -m app.evals.scorecard --held-out

check: check-api check-web

check-api:
	cd apps/api && uv run ruff format --check . && uv run ruff check . && uv run mypy && uv run pytest -q

check-web:
	cd apps/web && npm run lint && npm run typecheck && npm test && npm run build

# Looks for known security flaws in the libraries used. Sends only their names and versions.
# The ignored one is in Pillow's ImageMath, which the app doesn't use, and has no fix yet.
audit:
	cd apps/api && uv audit --locked --preview-features audit-command \
		--ignore-until-fixed GHSA-rr9w-vmjp-9cg9
	cd apps/web && npm audit

# Uploads, asks, checks the source and deletes, in a separate copy of the app that is thrown
# away afterwards. Voyage and Ollama are replaced by stand-ins, so it costs nothing.
E2E = docker compose --project-directory . -f docker-compose.yml -f e2e/docker-compose.yml
e2e:
	$(E2E) up --build --detach --wait providers api worker web && python3 e2e/journey.py; result=$$?; \
		if [ $$result -ne 0 ]; then $(E2E) logs --no-color --tail 60 api worker web providers; fi; \
		$(E2E) down --volumes; exit $$result

# Reads a PDF inside the running worker, where fonts and models differ from your machine
check-worker:
	docker compose cp apps/api/tests/fixtures/handbook.pdf worker:/tmp/handbook.pdf
	docker compose exec -T worker python -W ignore -m app.ingestion.reading /tmp/handbook.pdf \
		| grep -F "1 Leave > 1.1 Annual leave"
