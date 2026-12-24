# RAG

Ask questions about your own documents and get answers with citations.

- [Plan](docs/PLAN.md): architecture and decisions
- [Tasks](docs/TASKS.md): progress

## Run it

You need Docker.

```bash
cp .env.example .env   # then set POSTGRES_PASSWORD
make up
```

Open http://localhost:3000. `make down` stops everything and keeps your data.

`make logs` shows what the app has been doing. `make logs ID=...` shows only what belongs to one document or answer; an answer's ID is in the address of its “How was this answered?” page. Logs never hold your keys, questions or document text.

The app spends at most $1 a day on Voyage. To change that, set `DAILY_SPEND_LIMIT_USD` in `.env` and run `make up` again.

Every night at 3, or as soon as the computer is awake after that, the database and your files are copied to `data/backups`. The newest 7 copies are kept and older ones deleted; change that with `BACKUPS_KEPT` in `.env`. `make backup` makes a copy right away. They are on the same disk as the app, so copy that folder somewhere else too if losing the computer would matter.

`make restore` lists the backups, and `make restore BACKUP=2026-12-25-030000` replaces what is in the app with that one, after asking and backing up the current data first. On a new computer, set up `.env`, put your copy of the folder in `data/backups`, and restore before using the app. Backups don't hold `.env`, so keep your Voyage key somewhere safe too.

The database password is set when the database is first created. Changing it in `.env` later does not change the database.

## Develop

You also need [uv](https://docs.astral.sh/uv/) and Node.js 24 or newer.

```bash
npm ci --prefix apps/web
make db      # start the database
make check   # formatting, linting, types, tests and web build
make e2e     # the whole journey in a throwaway copy of the app, for free
```

## Layout

- `apps/api`: FastAPI backend and background worker
- `apps/web`: Next.js interface
- `evals`: quality tests
- `e2e`: end-to-end test and its stand-ins for Voyage and Ollama
- `data`: your documents (never committed)
