# Data model and API

All ids are UUIDv7 (`uuid` column), except turn ids: uuid5 of (interview id, turn index), so re-running a graph node cannot duplicate a turn. All tables have `created_at`, `updated_at` (timestamptz). `EMBED_DIM` comes from config and must match the embedding model.

## Tables

| Table | Key columns |
|---|---|
| `users` | id, email (unique), password_hash, role (`candidate`/`reviewer`/`admin`), git_emails text[] |
| `refresh_tokens` | id, user_id, token_hash, expires_at, revoked_at |
| `resumes` | id, user_id, filename, text_encrypted bytea, parsed_json jsonb, status (`uploaded`/`parsing`/`parsed`/`failed`), error, prompt_version |
| `projects` | id, user_id, resume_id null, name, description, stack text[], confirmed bool (the repo is a row in `repos`) |
| `claims` | id, project_id, text, kind (`metric`/`feature`/`tech`), status (`supported`/`unverified`), evidence_chunk_ids uuid[], evidence jsonb (`path`, `start_line`, `end_line` per chunk) |
| `repos` | id, project_id (unique), url, commit_sha, status (`pending`/`queued`/`running`/`done`/`failed`), stage (progress text), error, stats jsonb, summary text, signals jsonb |
| `repo_jobs` | id, repo_id, arq_job_id, status, attempts, started_at, finished_at, error |
| `code_nodes` | id, repo_id, kind (`file`/`class`/`function`), path, name, start_line, end_line, language, authored_share real, centrality real, hotspot_rank int |
| `code_edges` | id, repo_id, src_node_id, dst_node_id, kind (`imports`/`calls`/`defines`) |
| `code_chunks` | id, repo_id, node_id null, path, start_line, end_line, content text (redacted), content_hash, authored_share, summary text, embedding vector(EMBED_DIM) |
| `summary_cache` | id, content_hash, prompt_version, model_tier, data jsonb (a `repo_summarize` result); unique (content_hash, prompt_version, model_tier) |
| `interviews` | id, candidate_id, mode (`interview`/`practice`), status (`created`/`active`/`scoring`/`done`/`failed`), error, time_limit_s, token_budget, project_ids uuid[], project_names text[], topic_plan jsonb, topics_covered int, started_at, ended_at |
| `turns` | id (uuid5), interview_id, idx, role (`interviewer`/`candidate`), text, topic_id, topic, difficulty, citations jsonb, expected_points jsonb, followup_json jsonb, spoken bool, stt_confidence real null |
| `scores` | id, interview_id, dimension, score int (1–4), confidence real, quote text, turn_id null, code_ref text null (`path:start-end`), rationale, flagged bool, source (`ai`/`human`), grader_id |
| `reports` | id, interview_id (unique), recommendation (`strong`/`mixed`/`weak`/`insufficient_evidence`), summary, signals jsonb, decision (`advance`/`hold`/`reject`/null), decided_by, prompt_versions jsonb, models jsonb |
| `llm_calls` | id, interview_id null, repo_id null (not foreign keys), prompt_id, prompt_version, model, tokens_in, tokens_out, cost_usd numeric null, latency_ms, ok bool, error |
| `eval_labels` | id, item_type (`question`/`score`), item_id, grader_id, labels jsonb |

The interview engine's own state is not in these tables: LangGraph's `AsyncPostgresSaver` (`langgraph-checkpoint-postgres`) creates and owns `checkpoints`, `checkpoint_blobs`, `checkpoint_writes` and `checkpoint_migrations` on first use, keyed by thread id = interview id. Alembic does not manage them.

Indexes: `code_chunks USING hnsw (embedding vector_cosine_ops)`; `(repo_id, path)` on nodes and chunks; `(interview_id, idx)` unique on turns; `(interview_id, dimension, source, grader_id)` unique on scores, so a human grade sits beside the AI's instead of replacing it.

## REST endpoints (prefix `/api/v1`, except `/health`)

Any signed-in user can act as a candidate on their own data; `owner` is the user who created the item. Admins pass every role check.

| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | `/health` (no prefix) | public | `{status, db, redis}`; 503 when degraded |
| GET | `/config` | public | `{demo_mode, voice_enabled}` for the UI before sign-in |
| POST | `/auth/register` | public | email, password → user |
| POST | `/auth/login` | public | → `{access_token, refresh_token}` |
| POST | `/auth/refresh` | public | rotate refresh token |
| GET | `/auth/me` | any | current user |
| PATCH | `/auth/me` | any | update `git_emails` |
| POST | `/resumes` | any | multipart PDF upload (≤ 5 MB), queues parsing |
| GET | `/resumes` | any | own resumes |
| GET | `/resumes/{id}` | owner | status + skills |
| GET | `/projects` | any | own projects with claims and repo |
| POST | `/projects` | any | add by hand `{name, description, repo_url?}` |
| PATCH | `/projects/{id}` | owner | edit `name`, `description`, `stack`, `confirmed` |
| DELETE | `/projects/{id}` | owner | delete with its repo and analysis |
| POST | `/projects/{id}/repo` | owner | link or replace the repo `{url}` (public GitHub) → repo; a new one starts `pending` |
| POST | `/repos/{id}/analyze` | owner | enqueue analysis (202) |
| GET | `/repos/{id}` | owner/reviewer | status, stage, stats, signals, summary |
| POST | `/interviews` | any | create `{project_ids, mode, time_limit_s}`; every repo must be analysed |
| GET | `/interviews` | any | own interviews |
| GET | `/interviews/{id}` | owner/reviewer (not practice) | state + turns |
| POST | `/interviews/{id}/end` | owner | end early → scoring |
| GET | `/interviews/{id}/report` | owner (limited) / reviewer (full) | report |
| PATCH | `/reports/{id}/scores/{score_id}` | reviewer | override score (stored beside the AI's as `source=human`) |
| PATCH | `/reports/{id}/decision` | reviewer | set decision |
| GET | `/reviewer/interviews` | reviewer | latest 200 interviews (no practice runs) |
| POST | `/voice/transcribe` | any | multipart audio → `{text, confidence}`; `confidence` is null for Gnani; 404 when voice is off |
| POST | `/voice/synthesize` | any | `{text}` → audio bytes; 404 when voice is off |
| DELETE | `/me/data` | any | delete own resumes, projects, repos, interviews, reports and checkpoints; the account stays |

Rate limits (fixed windows counted in Redis; 429 with `Retry-After`; skipped while Redis is down): register and login 10/min per IP; per user, resume uploads 10/h, new interviews 10/h, analyses 20/h, voice requests 20/min.

## WebSocket `/api/v1/interviews/{id}/ws`

First client message, within 10 s: `{"type":"auth","token":"<access>"}`. Only the candidate who owns the interview can connect.

Server → client (after each step: `feedback` in practice mode, then `status`, then the next `question`):
- `{"type":"question","turn_id","text","citations":[{"path","start_line","end_line"}],"topic","difficulty"}`. No audio: the UI reads it aloud through `POST /voice/synthesize`.
- `{"type":"status","time_left_s","topics_covered","topics_total"}`
- `{"type":"feedback","turn_id","covered_points","missing_points"}` (practice mode only)
- `{"type":"ended","report_url"}`
- `{"type":"error","code","message"}` with `code` one of `unauthorized`, `not_found`, `bad_message`, `ai_unavailable`

Client → server:
- `{"type":"answer","turn_id","text","spoken?","stt_confidence?"}`. `turn_id` is required; an answer to any question but the current one is ignored. `spoken` defaults to false, `stt_confidence` to null.
- `{"type":"end"}` (the server also ends the interview when time runs out)
