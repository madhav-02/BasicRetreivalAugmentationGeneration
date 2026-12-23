# Task list

Breakdown of [PLAN.md](PLAN.md). Tasks run top to bottom, and each is one small change with its own check and its own local git commit.

**Rules**
- A task is ticked only after its check has been run and passed.
- Nothing is committed until you approve it. Approved commits are pushed to `origin main`.
- Tests are written inside the task they cover, not saved for later.
- Tasks marked **[You]** need something only you can do.
- Tasks marked **[$]** call paid APIs. Expected cost is stated before the first run.

## Phase 0: Foundation

- [x] **0.1 Repository.** `git init`, folder layout, `.gitignore`, README. *Check:* `.env` and uploaded files are ignored by git.
- [x] **0.2 API skeleton.** FastAPI project on Python 3.12 with `uv`, and a `/health` route. *Check:* `/health` returns OK.
- [x] **0.3 API quality tools.** Ruff, type checking, pytest. *Check:* all three pass.
- [x] **0.4 Settings.** Typed config from `.env`, plus `.env.example`. *Check:* a missing required setting gives a clear startup error.
- [x] **0.5 Database.** Postgres + pgvector in Docker Compose, bound to `127.0.0.1`. *Check:* the vector extension loads and data survives a restart.
- [x] **0.6 Migrations.** SQLAlchemy and Alembic connected to the database. *Check:* migrate up and down cleanly; `/health` reports database status.
- [x] **0.7 Worker.** Procrastinate worker with a test job. *Check:* a queued job runs, and a failing job is retried.
- [x] **0.8 Web skeleton.** Next.js, TypeScript and Tailwind page showing API health. *Check:* the page shows "connected".
- [x] **0.9 One-command start.** API, worker and web added to Compose. *Check:* `docker compose up` starts everything healthy from scratch.
- [x] **0.10 CI.** GitHub Actions workflow for lint, types and tests. *Check:* the same commands pass locally. It runs on GitHub only if you choose to push there.

## Phase 1: Simplest complete RAG

**Ingestion**
- [x] **1.1 [You] Keys, model and documents.** Put the Voyage key in `.env`; install Ollama and download `qwen3.5:4b`; add 5-10 real documents to a git-ignored folder. *Check:* settings load without printing the key, and the model answers a test prompt.
- [x] **1.2 Document tables.** `documents` and `chunks` with migration. *Check:* deleting a document deletes its chunks.
- [x] **1.3 Upload.** Save a PDF, hash it, reject duplicates, wrong types and oversized files. *Check:* tests cover each case.
- [x] **1.4 Parsing.** Docling behind a small parser interface, returning text, headings and pages. *Check:* review the output of your hardest PDF together.
- [x] **1.5 Chunking.** Structure-aware splitting at about 250 tokens. *Check:* tests for size, headings, page numbers and tables.
- [x] **1.6 Embedding client. [$]** Voyage client with batching, timeouts and retries. *Check:* fake-provider tests pass, then one real call returns 1024 numbers.
- [x] **1.7 Ingestion job. [$]** Join parse, chunk, embed and store, with status updates. *Check:* a PDF reaches "ready"; running it twice creates no duplicate chunks.

**Answering**
- [x] **1.8 Vector search. [$]** Return the closest chunks to a question. *Check:* a known question finds the right passage.
- [x] **1.9 Answer generation.** Local model call through Ollama with grounding prompt, "not in your documents" behaviour and token usage. *Check:* one answerable and one unanswerable question behave correctly.
- [x] **1.10 Citations.** Number the passages, check the model's [n] citations, and map them to chunk and page. *Check:* cited text appears on the cited page.
- [x] **1.11 Streaming endpoint. [$]** Stream text, citations, completion and errors to the browser. *Check:* text arrives progressively; a provider error ends the stream cleanly.

**Interface**
- [x] **1.12 Upload page.** Upload a file and watch its status. Block other websites from sending requests to the local API. *Check:* works in the browser.
- [x] **1.13 Ask page. [$]** Question box, streamed answer, citation list. *Check:* full flow works in the browser with a real PDF.

## Phase 2: Evals

- [x] **2.1 Question format.** File format and validator for question, expected answer and source passage. *Check:* invalid entries are rejected.
- [x] **2.2 [You + me] Questions. [$]** I draft 40-50 from your documents and you correct them; 10 are set aside as a final test. *Check:* you approve every expected answer.
- [x] **2.3 Retrieval score. [$]** recall@8 and MRR. *Check:* the maths matches a hand-worked example.
- [x] **2.4 Answer score. [$]** LLM judge for correctness, source support and refusals. *Check:* compare with your own scores on 10 answers.
- [x] **2.5 Scorecard.** One command that saves results and compares runs, with cost and speed. *Check:* two runs produce a comparison.
- [x] **2.6 Baseline and model choice.** Record the baseline. You chose to keep `qwen3.5:4b` without testing other models. *Check:* results recorded and you pick the model.

## Phase 3: Better retrieval

Tasks 3.1-3.5 end with a scorecard run. A change that doesn't help is removed.

- [ ] **3.1 Keyword search.** Postgres full-text index and query. *Check:* exact names and codes are found.
- [ ] **3.2 Hybrid merge. [$]** Combine both searches with rank fusion. *Check:* fusion tests pass; score compared with baseline.
- [ ] **3.3 Reranking. [$]** Rerank 40 candidates, keep 8, and fall back to the merged order if the reranker fails. *Check:* fallback test passes; score compared.
- [ ] **3.4 Follow-up rewriting. [$]** Turn "what about the second one?" into a full question. *Check:* follow-up questions added to the evals and scored.
- [ ] **3.5 Tuning. [$]** Try chunk size, number of chunks and prompt wording, one at a time. *Check:* best settings recorded with evidence.
- [ ] **3.6 Final check. [$]** Run the 10 set-aside questions. *Check:* compared with the 90% targets, and any gap explained.

## Phase 4: Product experience

- [ ] **4.1 Chat storage.** Tables and endpoints for conversations, messages and citations. *Check:* a chat survives a restart.
- [ ] **4.2 Chat interface. [$]** Conversation sidebar, new chat, delete, stop button. *Check:* browser test of each.
- [ ] **4.3 Safe Markdown.** Formatted answers with unsafe HTML, remote images and links blocked. *Check:* a malicious sample does nothing.
- [ ] **4.4 Document list.** Status, errors, retry and delete. *Check:* deleted content can no longer be retrieved, and its file is gone.
- [ ] **4.5 Document filter. [$]** Ask within selected documents only. *Check:* other documents never appear in results.
- [ ] **4.6 Page viewer.** Click a citation to open the PDF at that page. *Check:* opens the correct page.
- [ ] **4.7 Passage highlight.** Highlight the cited text, or just show the page if no match is found. *Check:* both cases work.
- [ ] **4.8 Word, Markdown and text files. [$]** Cite by heading where there are no pages. *Check:* one file of each type works end to end.
- [ ] **4.9 OCR. [$]** Detect and process scanned PDFs. *Check:* a scan becomes searchable.
- [ ] **4.10 Feedback.** Thumbs up/down with an optional note. *Check:* feedback is stored against the answer.

## Phase 5: Hardening

- [ ] **5.1 Traces.** Save question, candidates, scores, timings, tokens, cost and versions. *Check:* every answer has a trace.
- [ ] **5.2 Trace page.** Show why an answer came out the way it did. *Check:* a wrong answer can be diagnosed from the page.
- [ ] **5.3 Structured logs.** Request IDs across API and worker, with no keys or document text. *Check:* follow one upload through the logs.
- [ ] **5.4 Spending cap.** Daily limit checked before every paid call. *Check:* calls are refused at the limit with a clear message.
- [ ] **5.5 [You] Provider limits.** Set spending limits in the provider consoles where available. *Check:* you confirm.
- [ ] **5.6 Provider failures.** Consistent handling of timeouts, rate limits and outages. *Check:* simulate each one.
- [ ] **5.7 Crash recovery.** Detect and resume stuck jobs. *Check:* kill the worker mid-upload and it recovers.
- [ ] **5.8 Resource limits.** Page limits, one document at a time, worker memory cap. *Check:* a huge PDF fails cleanly and the app stays up.
- [ ] **5.9 Prompt injection test. [$]** Documents containing hostile instructions added to the evals. *Check:* instructions are ignored.
- [ ] **5.10 Backup.** Nightly copy of database and files, with old copies removed. *Check:* a backup is created on schedule.
- [ ] **5.11 Restore.** Restore command. *Check:* restores into an empty system and answers a question.
- [ ] **5.12 End-to-end test.** Automated upload, ask, cite and delete, with providers faked. *Check:* passes in the CI commands.
- [ ] **5.13 Security review.** Review the code, dependencies and exposed ports. *Check:* serious findings fixed.
- [ ] **5.14 User guide.** Setup, daily use, backup and troubleshooting. *Check:* following it from a fresh clone works.

## Phase 6: Deployment (optional)

- [ ] **6.1 [You] Server and Tailscale.** Choose a server and create the accounts. *Check:* you can connect to it.
- [ ] **6.2 Production Compose file.** Production builds, automatic restart, no public ports. *Check:* runs locally in production mode.
- [ ] **6.3 Deploy.** Install on the server with private access. *Check:* opens from your phone, not from the public internet.
- [ ] **6.4 Off-server backups and alerts.** Encrypted copies elsewhere, and a notification when the app is down. *Check:* test restore and test alert.
- [ ] **6.5 Update and rollback.** Scripted, with a backup first. *Check:* roll back once on purpose.
