# Build plan (MVP first, small testable steps)

Each step: one focused change, its tests, a commit or a few, then stop for review. Branch names and commit schedule refer to `GIT_WORKFLOW.md` (6 feature branches, 13 `--no-ff` merges into `main`, and ~65–90 atomic Conventional Commits — always > 50 total — timestamped in evening hours `18:30`–`23:30` IST across July–August 2026, 1–2 commits/day with weekends and occasional 1–2 day gaps skipped). "Done when" is the acceptance test.

**MVP = Phases 0–4** (text interview, end-to-end, with report). Voice, practice mode and polish come after. If you fall behind, skip in this order: streaming voice → practice mode → context caching → claim matching → authorship template detection → reviewer override UI (keep the API).

---

## Phase 0: Scaffold (branch `feat/backend-core`)

**Step 0.1 Repo skeleton.** `backend/` with `pyproject.toml` (uv or pip-tools), ruff, mypy, pytest; `.gitignore`, `.env.example`, `Makefile`, empty `docs/`.
Done when: `make lint` and `make test` pass on an empty test.

**Step 0.2 Docker Compose.** Services `db` (pgvector/pgvector:pg16), `redis`, `api` (uvicorn reload). `GET /health` returns `{status:"ok", db:true, redis:true}`.
Done when: `make up && curl localhost:8000/health` is ok; an integration test hits `/health`.

**Step 0.3 Config + DB session.** pydantic-settings `Settings`; async SQLAlchemy engine; Alembic init; first migration runs `CREATE EXTENSION vector`.
Done when: `make migrate` works on a fresh DB; test asserts the `vector` extension exists.

**Step 0.4 CI.** GitHub Actions: ruff, mypy, pytest with a Postgres+pgvector service container.
Done when: CI is green on the PR.

→ **PR #1 into main.**

## Phase 1: Auth + LLM layer (branch `feat/backend-core`)

**Step 1.1 Users table + auth endpoints.** `users` migration; `POST /auth/register`, `POST /auth/login`, `POST /auth/refresh`, `GET /auth/me`. argon2 hashing, JWT access/refresh.
Done when: tests cover register, login, wrong password 401, expired token 401, refresh.

**Step 1.2 Role guard.** `require_role("reviewer")` dependency.
Done when: candidate gets 403 on a reviewer-only test route.

**Step 1.3 LLM provider interface + fake.** `LLMProvider`, `EmbeddingProvider`, `LLMResult`, `FakeLLMProvider` that returns fixtures keyed by `prompt_id`.
Done when: unit test calls the fake and gets a validated Pydantic object.

**Step 1.4 Gemini adapter.** `GeminiProvider` with JSON schema output, retry on 429/5xx, one repair retry on validation error, `llm_calls` logging, cost from a price table.
Done when: unit tests with a mocked client cover success, repair retry, and hard failure; one `@live` test passes with a real key.

**Step 1.5 Gemini embeddings.** `embed()` batched; `EMBED_DIM` checked against the returned vector length at startup.
Done when: `@live` test embeds 3 strings; mismatch raises a clear error.

→ **PR #2 into main.**

## Phase 2: Resume + repo analysis (branch `feat/repo-analysis`)

**Step 2.1 Resume upload + text extraction.** `POST /resumes` (PDF ≤ 5 MB), pdfplumber, store encrypted text.
Done when: fixture PDF → text; non-PDF → 415; > 5 MB → 413.

**Step 2.2 Resume parsing prompt.** `resume_parse` prompt (PROMPTS.md §1) → `projects`, `skills`, `claims`, `links`.
Done when: fake-LLM test persists rows; `@live` test on 2 fixture resumes returns valid JSON.

**Step 2.3 Project ↔ repo linking.** `POST /projects/{id}/repo`, `GET /projects`; URL validation (github.com only, public).
Done when: tests for valid, invalid and duplicate URLs.

**Step 2.4 Arq worker + job status.** `worker` service; `repo_jobs` table; `POST /repos/{id}/analyze` enqueues; `GET /repos/{id}` shows status.
Done when: a no-op job moves `queued → running → done` in an integration test.

→ **PR #3 (after 2.4) into main.**

**Step 2.5 Safe clone.** Clone with caps, hooks disabled, no checkout of skipped paths; cleanup.
Done when: test clones a tiny public fixture repo (or a local bare repo) and enforces file/size caps.

**Step 2.6 Secret scan + redact.** gitleaks (binary in worker image) or a regex fallback.
Done when: fixture file with a fake AWS key is redacted before chunking.

**Step 2.7 tree-sitter parse + code graph.** Python and JS/TS: files, classes, functions, imports, calls → `code_nodes`, `code_edges`.
Done when: fixture repo yields expected node/edge counts (golden test).

→ **PR #4 (after 2.7) into main.**

**Step 2.8 Authorship.** `git log --numstat` + `git blame` → `authored_share` per file/function for confirmed emails; soft signals with explanations.
Done when: fixture repo with two authors gives correct shares (± 1%).

**Step 2.9 Hotspots + chunks + embeddings.** Rank, chunk, embed, store in `code_chunks` with HNSW index.
Done when: similarity search for a known function name returns its chunk in top 3.

**Step 2.10 Summaries + claim matching.** `repo_summarize` prompt bottom-up, cached by content hash; claims linked or marked `unverified`.
Done when: rerun on the same SHA makes zero new LLM calls.

→ **PR #5 (after 2.10) into main.**

## Phase 3: Interview engine (branch `feat/interview-engine`)

**Step 3.1 Interview tables + create endpoint.** `interviews`, `turns`; `POST /interviews` (choose projects, mode, time limit).
Done when: tests create an interview and reject projects not yet analysed.

**Step 3.2 Topic planner.** Deterministic planner from claims + hotspots + stack gaps.
Done when: unit test on fixture data gives a stable, ordered topic list.

**Step 3.3 Question generation + validator.** `question_gen` prompt with retrieved chunks; validator checks the cited path/lines exist and are candidate-authored; regenerate up to 2×.
Done when: fake-LLM tests for a valid citation, a bad path, and lines outside authored code.

**Step 3.4 Follow-up decision.** `followup_decide` prompt → `next_action`.
Done when: tests drive each branch (followup, harder, next_topic) with fixtures; max 2 follow-ups per topic enforced.

**Step 3.5 LangGraph wiring + checkpoints.** Graph from ARCHITECTURE §5, Postgres checkpointer, time and token budget stops.
Done when: a scripted 6-turn interview with the fake LLM reaches `Wrap`; killing and resuming continues from the last turn.

**Step 3.6 WebSocket API.** `WS /interviews/{id}/ws` (JWT in query or first message); messages per DATA_MODEL_AND_API.md.
Done when: integration test plays a full text interview over WS.

**Step 3.7 Scoring + report.** `rubric_score` prompt; `scores`, `reports`; `GET /interviews/{id}/report`; reviewer `PATCH` overrides + decision.
Done when: each score has a quote that appears verbatim in the transcript and a valid `file:line`; candidate cannot set the decision (403).

**Step 3.8 Injection canary.** Detector for planted instructions in resume/repo; stored as a signal; never changes score.
Done when: red-team fixture repo produces a signal and unchanged scores vs a clean twin.

→ **PR #6 (after 3.5) and PR #7 (after 3.8) into main.**

## Phase 4: Frontend MVP (branch `feat/frontend`)

Start this branch after PR #2 so auth exists. Generate TS types from `/openapi.json`.

**Step 4.1 Vite + React + TS + Tailwind + router + Query; API client with token refresh.**
**Step 4.2 Login / register pages.**
**Step 4.3 Upload resume + project list + repo linking + analysis status polling.**
**Step 4.4 Interview chat page over WebSocket** (question card shows cited `file:line`, timer, end button).
**Step 4.5 Report page** (scores, quotes, code refs, signals with explanations, "AI recommendation, human decides" banner).
**Step 4.6 Reviewer dashboard** (list interviews, override scores, set decision).
Done when (each): Vitest component tests pass, and a manual click-through works against `make up`.

→ **PR #8 (after 4.3) and PR #9 (after 4.6) into main.** **MVP complete: tag `v0.1.0`.**

## Phase 5: Voice ("Gyani AI") (branch `feat/voice`)

**Step 5.1 Confirm the provider API.** Read the docs for your key, write `docs/VOICE_PROVIDER.md` (endpoints, auth, formats, limits). No code until this exists.
**Step 5.2 `SpeechProvider` + `FakeSpeechProvider` + `POST /voice/transcribe`, `POST /voice/synthesize`.**
**Step 5.3 Gyani adapter.** Done when: `@live` test transcribes a fixture WAV and synthesises a sentence.

→ **PR #10 (after 5.3) into main.**
**Step 5.4 Frontend voice mode.** MediaRecorder per answer, play question audio, show transcript before sending (candidate can edit).
**Step 5.5 STT confidence shown in report;** rubric reminder that fluency is not scored.

→ **PR #11 (after 5.5) into main.**

## Phase 6: Evals + polish (branch `feat/evals`)

Follow `EVALS.md`. Steps: 6.1 dataset folders + fixtures; 6.2 groundedness auto-metric; 6.3 consistency runner (5× rescoring); 6.4 cost/latency report from `llm_calls`;

→ **PR #12 (after 6.4) into main.**

6.5 injection suite; 6.6 human-label collection (simple labelling page or Google Sheet export); 6.7 agreement metrics (weighted κ, Spearman); 6.8 `make eval-smoke` in CI; 6.9 README results table, practice mode, deployment (Render/Fly/Railway free tier + Neon or Supabase Postgres with pgvector), demo video.

→ **PR #13 (after 6.9) into main.** **Done = tag `v1.0.0`** with README numbers filled from real runs.
