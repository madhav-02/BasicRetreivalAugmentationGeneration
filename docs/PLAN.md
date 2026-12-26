# RAG app: build plan

## Goal

A personal app where you upload documents (PDF, Word, Markdown, text), ask questions, and get streamed answers with citations that open the source page. If the documents don't contain the answer, it says so.

**Your choices:** single user, Python + Next.js, low-cost hosted APIs for search, and a free local model for answers.

**What "production grade" means here:** answers are measured, failures are recoverable, costs are capped, data is backed up, and every answer can be traced. It does not mean signup, multi-tenancy, Kubernetes or a separate vector database; one user needs none of those.

## How it works

RAG is two pipelines that share a database.

**Ingestion, once per document**

```
upload -> save file -> queue job -> parse -> chunk -> embed -> store in Postgres
```

**Answering, once per question**

```
question -> rewrite as standalone question
         -> vector search + keyword search -> merge -> rerank -> top 5 chunks
         -> local model answers from those chunks -> stream text + citations
```

| Term | Meaning |
|---|---|
| Chunk | A passage of a document, small enough to search precisely |
| Embedding | A list of numbers representing meaning; similar passages have similar numbers |
| Hybrid search | Vector search finds similar meaning; keyword search finds exact names, codes and IDs |
| Rerank | A slower, more accurate model re-sorts the best candidates |
| Eval | A fixed set of questions with known answers, used to score every change |

Most bad RAG answers are retrieval failures: the right passage never reached the model. That is why this plan measures retrieval separately from answers.

## Stack

| Part | Choice | Why |
|---|---|---|
| API | FastAPI, Python 3.12 via `uv` | Streaming and typed requests. The system Python is 3.9, so `uv` manages its own |
| Web | Next.js, TypeScript, Tailwind | Chat UI and document viewer |
| Database | Postgres + pgvector | Documents, vectors, keyword index, chats and jobs in one place, with one backup |
| Jobs | Procrastinate (queue stored in Postgres) | Retries without adding Redis |
| Parsing | Docling | Keeps headings, tables and page numbers; runs locally; OCR for scans |
| Embeddings | Voyage `voyage-4`, 1024 dimensions | $0.06 per million tokens, first 200 million free |
| Reranker | Voyage `rerank-3` | $0.05 per million tokens, first 200 million free |
| Answers | Google Gemini, `gemini-3.5-flash-lite` | Free to start with, and works on a server; a local model through Ollama is still one setting away |
| Local run | Docker Compose | One command starts everything |

No LangChain or LlamaIndex. The core pipeline is small, and writing it directly means you can understand and debug every step.

**Answer model:** at first `qwen3.5:4b` on your Mac, chosen on its baseline scores. Since 26 December 2026 `gemini-3.5-flash-lite`, because other people can't use a model that runs on your Mac. It hasn't been scored yet, so the scores in this plan are for `qwen3.5:4b`. On the free plan Google may read and use what it receives, so billing has to be on before others upload private documents.

### Estimated cost

Answers cost nothing on Gemini's free plan. With billing on they cost $0.30 per million tokens read and $2.50 per million written, about $0.0006 per question. Search costs one small embedding per question, plus reranking about 6,000 tokens, all well inside Voyage's free allowance.

Embedding 1,000 documents of 30 pages is roughly 18 million tokens, well inside Voyage's free allowance.

**Privacy:** original files stay on your machine, and answers are written on it. Extracted text and questions go to Voyage for embedding and reranking. Review Voyage's data retention settings before uploading anything sensitive.

## Key design decisions

1. **Chunk by structure.** Split on headings and paragraphs, about 250 tokens each (500 mixed too many topics in one passage), and keep tables whole where possible. Store the page number and heading path with every chunk, and include the document title and headings in the embedded text.
2. **Exact vector search first.** At personal scale, scanning all vectors should be fast and never misses a match. Add an HNSW index only if measured search time exceeds 200 ms.
3. **Merge searches by rank.** Vector and keyword scores aren't comparable, so use reciprocal rank fusion. Take 40 candidates from each, rerank the best 20 (40 did no better), keep 5. If reranking fails, use the first 8.
4. **Check every citation.** Number the passages sent to the model and ask it to cite them like [2]. Keep only citations that point to a passage it was given, and map each to its chunk and page. Local models have no built-in citations, so this check is what makes them trustworthy.
5. **Make ingestion safe to repeat.** Hash each file to detect duplicates. Replace a document's chunks in one transaction, so a crash never leaves it half indexed.
6. **Record the embedding model on every chunk.** Changing to an incompatible model requires re-embedding everything.
7. **Treat documents as untrusted.** A PDF can contain text such as "ignore your instructions". The answering model gets no tools, and its output is rendered as sanitised Markdown.

### Data model

- `documents`: filename, file hash, status, error, page count
- `chunks`: document, position, text, heading path, page range, embedding, embedding model, keyword index
- `conversations` and `messages`: chat history
- `message_citations`: message, chunk, quoted text, page
- `query_traces`: rewritten question, candidates with scores, timings, tokens, cost, model, prompt version, feedback

### Layout

```
apps/api/app/
  routes/       documents, chat, health
  ingestion/    parse, chunk, embed, worker tasks
  retrieval/    search, fusion, rerank
  generation/   prompts, answer, citations
  evals/        question format, scoring, saved runs (questions and results stay in data/)
  db/           models, migrations
apps/web/       Next.js app
docs/           plan and decisions
docker-compose.yml
```

## Build phases

Each phase ends with something that works.

### Phase 0: Foundation
Repo, Docker Compose, migrations, typed settings, linting, tests and CI. Secrets live in a git-ignored `.env`.

**Done when:** one command starts all services and the health check passes.

### Phase 1: Simplest complete RAG
Upload a PDF, process it in the worker, run vector search only, and stream a cited answer to a basic page.

**Done when:** you can ask about a real PDF and confirm the cited page supports the answer.

### Phase 2: Evals
Write 40-50 questions over your own documents: direct facts, exact terms, tables, multi-passage questions, and about 10 that the documents can't answer.

Measure:
- **Retrieval:** was the right passage in the top 8 (recall@8), and how high did it rank (MRR)?
- **Answers:** correctness, support from the sources, and correct refusals. An LLM judge scores these, and you spot-check its scores by hand.

**Done when:** one command prints a scorecard and we have a saved baseline.

**Baseline, 23 December 2026** (40 questions, `qwen3.5:4b`, two runs):

| Measure | Score |
|---|---|
| recall@8 | 93.8% |
| MRR | 0.802 |
| Correct answers | 30 and 31 of 32 |
| Backed by the cited sources | 25 of 31, both times |
| Unanswerable questions refused | 8 of 8 |
| Whole answer after | about 6 seconds |

The weakest part is citing: some right answers don't cite the passage they rely on.

**After Phase 3, 25 December 2026** (62 questions, before tuning):

| Measure | Score |
|---|---|
| recall@8 | 100% |
| MRR | 0.901 |
| Correct answers | 45 of 50 |
| Backed by the cited sources | 40 of 51 |
| Unanswerable questions refused | 11 of 12 |
| Whole answer after | about 6 seconds |

**Tuning**, on the passages saved by that run:

- **5 passages instead of 8: kept.** Every source needed was in the first 5 for all 50 answerable questions (first 4: 49, first 3: 47), and the model has 37% less to read.
- **Answering only what was asked: kept.** Most unsupported statements were extras nobody asked for. Of 7 weak answers tried again, 5 were correct with the new prompt and 2 with the old one. That is a small sample.
- **Passage size: not tried again.** 250 tokens did better than 500 when passages were first made.

**Final check, 25 December 2026** (the 10 questions set aside, asked once, after tuning):

| Measure | Score | Target |
|---|---|---|
| recall@5 | 100% | 90% |
| Correct answers | 7 of 8 | |
| Backed by the cited sources | 9 of 10 | |
| Unanswerable questions refused | 0 of 2 | 90% |
| Whole answer after | about 4 seconds | |

- **Refusals missed the target.** Both replies said truthfully that the documents don't give the answer, but in other words than the fixed sentence, so the app treated them as answers. The shorter-answer instruction caused this: on 10 unanswerable tuning questions, exact refusals fell from 10 to 8.
- **Fixed afterwards**, using tuning questions only: the rule is repeated after the passages, and a refusal followed by an explanation is recognised. That gave 9 of 10, with 11 of 11 answerable questions still answered. The final check wasn't repeated, since questions that led to a change are no longer a fair test, so the 90% target isn't confirmed on unseen questions.
- **The answer marked wrong** left out that lodging always needs a receipt.

### Phase 3: Better retrieval
Add keyword search, then reranking, then question rewriting for follow-ups. Add one at a time and keep it only if the scorecard improves.

**Initial targets:** recall@8 of at least 90%, and at least 90% of unanswerable questions refused. Revisit them after the baseline.

### Phase 4: Product experience
Conversation history, document list with progress and errors, delete and retry, filter by document, click a citation to open its page, thumbs up/down, Word and Markdown uploads, OCR.

**Done when:** you can use it daily without touching the terminal.

### Phase 5: Hardening
- Timeouts, limited retries and clear messages when a provider is down
- File type, size and page limits
- A daily spending cap enforced in the app, plus limits in provider consoles
- Structured logs, plus a page showing the trace behind any answer
- Nightly backup of the database and files, with a tested restore
- Evals run on demand before prompt or retrieval changes, since they cost money

**Done when:** killing the worker mid-upload recovers cleanly and a backup restores into an empty system.

### Phase 6: Deployment (optional)
Until now everything listens only on `127.0.0.1`, so no login is needed. To reach it from other devices, run the same Compose setup on a small server behind a private network such as Tailscale. Do not expose it to the public internet without adding a login.

## Testing

- **Unit:** chunking, rank fusion, citation mapping
- **Integration:** upload to searchable chunks against a real Postgres, with providers faked
- **End to end:** upload, ask, open a citation, delete; then confirm deleted content is no longer retrievable
- **Quality:** the eval scorecard, compared with the last saved result

## Risks

| Risk | Response |
|---|---|
| Poor text from scans or complex tables | Test your hardest documents in Phase 1; swap the parser behind one interface if needed |
| Docling uses too much memory on a 16 GB Mac | Process one document at a time and cap worker memory |
| The local model isn't accurate enough | Phase 2 shows this early; changing model, or moving to a hosted one, is one setting |
| Tuning to the eval set | Keep 10 questions aside and check them only at the end of a phase |

## What you need to provide

1. A Voyage API account, with its key in `.env` (never pasted in chat), and a Gemini API key next to it.
2. Five to ten real documents, including at least one difficult one.
3. Help writing the eval questions, because you know what a correct answer looks like.
