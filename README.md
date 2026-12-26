# RAG

Ask questions about your own documents and get answers with citations.

- [User guide](docs/GUIDE.md): setup, daily use, backups and fixing problems
- [Plan](docs/PLAN.md): architecture and decisions
- [Tasks](docs/TASKS.md): progress

## Run it

You need Docker, and API keys for [Voyage](https://dash.voyageai.com) and [Gemini](https://aistudio.google.com/apikey). The [guide](docs/GUIDE.md#set-it-up) explains each step.

```bash
cp .env.example .env   # then set POSTGRES_PASSWORD, VOYAGE_API_KEY and GEMINI_API_KEY
make up
```

Open http://localhost:3000. `make down` stops everything and keeps your data.

## Develop

You also need [uv](https://docs.astral.sh/uv/) and Node.js 24 or newer.

```bash
npm ci --prefix apps/web
make db      # start the database
make check   # formatting, linting, types, tests and web build
make e2e     # the whole journey in a throwaway copy of the app, for free
make audit   # known security flaws in the libraries used
```

## Layout

- `apps/api`: FastAPI backend and background worker
- `apps/web`: Next.js interface
- `evals`: quality tests
- `e2e`: end-to-end test and its stand-ins for Voyage and Gemini
- `data`: your documents (never committed)
