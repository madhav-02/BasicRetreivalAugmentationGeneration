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

The database password is set when the database is first created. Changing it in `.env` later does not change the database.

## Develop

You also need [uv](https://docs.astral.sh/uv/) and Node.js 24 or newer.

```bash
npm ci --prefix apps/web
make db      # start the database
make check   # formatting, linting, types, tests and web build
```

## Layout

- `apps/api`: FastAPI backend and background worker
- `apps/web`: Next.js interface
- `evals`: quality tests
- `data`: your documents (never committed)
