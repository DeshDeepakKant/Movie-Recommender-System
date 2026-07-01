# Data model and API

All ids are UUIDv7 (`uuid` column). All tables have `created_at`, `updated_at` (timestamptz). `EMBED_DIM` comes from config and must match the embedding model.

## Tables

| Table | Key columns |
|---|---|
| `users` | id, email (unique), password_hash, role (`candidate`/`reviewer`/`admin`), git_emails text[] |
| `refresh_tokens` | id, user_id, token_hash, expires_at, revoked_at |
| `resumes` | id, user_id, filename, text_encrypted bytea, parsed_json jsonb, status, prompt_version |
| `projects` | id, user_id, resume_id, name, description, stack text[], repo_url, confirmed bool |
| `claims` | id, project_id, text, kind (`metric`/`feature`/`tech`), status (`supported`/`unverified`), evidence_chunk_ids uuid[] |
| `repos` | id, project_id, url, commit_sha, status (`queued`/`running`/`done`/`failed`), error, stats jsonb, summary text, signals jsonb |
| `repo_jobs` | id, repo_id, arq_job_id, status, attempts, started_at, finished_at, error |
| `code_nodes` | id, repo_id, kind (`file`/`class`/`function`), path, name, start_line, end_line, language, authored_share real, centrality real, hotspot_rank int |
| `code_edges` | id, repo_id, src_node_id, dst_node_id, kind (`imports`/`calls`/`defines`) |
| `code_chunks` | id, repo_id, node_id, path, start_line, end_line, content text (redacted), content_hash, authored_share, summary text, embedding vector(EMBED_DIM) |
| `interviews` | id, candidate_id, mode (`interview`/`practice`), status, time_limit_s, token_budget, project_ids uuid[], topic_plan jsonb, graph_checkpoint jsonb, started_at, ended_at |
| `turns` | id, interview_id, idx, role (`interviewer`/`candidate`), text, topic_id, difficulty, citations jsonb, followup_json jsonb, stt_confidence real, audio_deleted bool |
| `scores` | id, interview_id, dimension, score int (1–4), confidence real, quote text, turn_id, code_ref text (`path:start-end`), rationale, source (`ai`/`human`), grader_id |
| `reports` | id, interview_id, recommendation (`strong`/`mixed`/`weak`/`insufficient_evidence`), summary, signals jsonb, decision (`advance`/`hold`/`reject`/null), decided_by, prompt_versions jsonb, models jsonb |
| `llm_calls` | id, interview_id null, repo_id null, prompt_id, prompt_version, model, tokens_in, tokens_out, cost_usd numeric, latency_ms, ok bool, error |
| `eval_labels` | id, item_type (`question`/`score`), item_id, grader_id, labels jsonb |

Indexes: `code_chunks USING hnsw (embedding vector_cosine_ops)`; `(repo_id, path)` on nodes and chunks; `(interview_id, idx)` unique on turns.

## REST endpoints (prefix `/api/v1`)

| Method | Path | Role | Purpose |
|---|---|---|---|
| POST | `/auth/register` | public | email, password → user |
| POST | `/auth/login` | public | → `{access_token, refresh_token}` |
| POST | `/auth/refresh` | public | rotate refresh token |
| GET | `/auth/me` | any | current user |
| PATCH | `/auth/me` | any | update `git_emails` |
| POST | `/resumes` | candidate | multipart PDF upload, starts parsing |
| GET | `/resumes/{id}` | owner | status + parsed result |
| GET | `/projects` | candidate | own projects + claims |
| PATCH | `/projects/{id}` | owner | edit, set `repo_url`, confirm |
| POST | `/repos/{id}/analyze` | owner | enqueue analysis |
| GET | `/repos/{id}` | owner/reviewer | status, stats, signals, summary |
| POST | `/interviews` | candidate | create `{project_ids, mode, time_limit_s}` |
| GET | `/interviews/{id}` | owner/reviewer | state + turns |
| POST | `/interviews/{id}/end` | owner | end early → scoring |
| GET | `/interviews/{id}/report` | owner (limited) / reviewer (full) | report |
| PATCH | `/reports/{id}/scores/{score_id}` | reviewer | override score (stored as `source=human`) |
| PATCH | `/reports/{id}/decision` | reviewer | set decision |
| GET | `/reviewer/interviews` | reviewer | list with filters |
| POST | `/voice/transcribe` | any | audio → `{text, confidence}` |
| POST | `/voice/synthesize` | any | text → audio |
| DELETE | `/me/data` | candidate | delete own resumes, repos, interviews |
| GET | `/health` | public | db + redis status |

## WebSocket `/api/v1/interviews/{id}/ws`

First client message: `{"type":"auth","token":"<access>"}`.

Server → client:
- `{"type":"question","turn_id","text","citations":[{"path","start_line","end_line"}],"topic","difficulty","audio_url?"}`
- `{"type":"status","time_left_s","topics_covered","topics_total"}`
- `{"type":"ended","report_url"}`
- `{"type":"error","code","message"}`

Client → server:
- `{"type":"answer","text","stt_confidence?"}`
- `{"type":"end"}`
