# Handoff pack: AI Interviewer

These files are the spec for building the AI Interviewer on a local Linux machine.

## How to use

1. Create an empty repo folder, e.g. `~/code/ai-interviewer`, and run `git init -b main`.
2. Copy every file here into `docs/` in the repo.
3. Push the empty repo to GitHub (private or public) so branches and PRs have a home.
4. Read `docs/`, then start with Step 0 of docs/PLAN.md:
   > Read docs/. Start with Step 0 of docs/PLAN.md. Work one step at a time, run the tests for that step, commit, and stop so I can review.
5. Review each step, then say "next step".

## Files

| File | What it is |
|---|---|
| `ARCHITECTURE.md` | Components, data flow, diagrams, for the final stack |
| `PLAN.md` | Ordered build steps, MVP first, each with a test and a "done when" |
| `DATA_MODEL_AND_API.md` | Postgres tables (pgvector) and REST/WebSocket endpoints |
| `PROMPTS.md` | The five prompts with JSON schemas |
| `EVALS.md` | Datasets, metrics, labelling, README reporting |
| `GIT_WORKFLOW.md` | Branches, commit style, PR and merge rhythm |

## Keys you need in `.env` (never commit it)

- `GEMINI_API_KEY` from Google AI Studio.
- `VOICE_PROVIDER_API_KEY` (and any extra IDs) for your "Gyani AI" voice account. See the note in ARCHITECTURE.md section 7: confirm the provider's exact API first.
- `JWT_SECRET` (any long random string: `openssl rand -hex 32`).
