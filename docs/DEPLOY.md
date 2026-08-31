# Deploying

Everything runs from one image, `deploy/Dockerfile`: the API also serves the built web client, so
the browser talks to a single origin and the interview WebSocket needs no extra setup. The worker
is the same image with another command.

Status: the image builds and serves the app locally (below). No hosted deployment has been made
yet, so `render.yaml` is written but untested.

## What it needs

| Piece | Choice | Note |
|---|---|---|
| Postgres 16 with pgvector | Neon or Supabase free tier, or any host with `CREATE EXTENSION vector` allowed | Migration 0001 enables the extension |
| Redis | Render Key Value, Upstash, or any Redis | Set eviction to `noeviction`: it is a job queue |
| API + web client | `deploy/Dockerfile`, default command | Listens on `$PORT` (8000 if unset). Health check: `/health` |
| Worker | `deploy/Dockerfile`, command `arq app.workers.settings.WorkerSettings` | Clones and reads candidate repos. Give it its own small container, as in `docker-compose.yml` |

Configuration is the same as `.env.example`. In production set at least `DATABASE_URL`,
`REDIS_URL`, `JWT_SECRET` (`openssl rand -hex 32`), `DATA_ENCRYPTION_KEY` (the same value for API
and worker, kept safe: losing it makes stored resumes unreadable), `LLM_PROVIDER=gemini`,
`GEMINI_API_KEY` and the three model names. Leave `VOICE_PROVIDER=off` until Gnani has said how
long it keeps audio (`docs/VOICE_PROVIDER.md`).

Run `alembic upgrade head` with the same settings before the first start and after each release
that adds a migration.

## Render

`render.yaml` is a Blueprint for the web service, the worker and a Key Value queue. In the Render
dashboard: New, Blueprint, pick this repository, then fill in the `ai-interviewer` group's secrets.
Render's free web services sleep when idle, so the first request after a pause is slow; background
workers need a paid plan.

## Trying the image locally

```sh
docker build -f deploy/Dockerfile -t ai-interviewer .
docker compose up -d db redis
docker run --rm -p 8000:8000 --network ai-interviewer_default \
  -e DATABASE_URL=postgresql+asyncpg://interviewer:interviewer@db:5432/interviewer \
  -e REDIS_URL=redis://redis:6379/0 -e LLM_PROVIDER=fake \
  -e JWT_SECRET=local-development-only-secret-not-for-production \
  -e DATA_ENCRYPTION_KEY=local-development-only-key-not-for-production \
  ai-interviewer
```

These are docker-compose.yml's development values, so the image can read the development
database. Then open http://localhost:8000. `LLM_PROVIDER=fake` runs it with canned replies, without a key.
