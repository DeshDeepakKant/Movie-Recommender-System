# AI Interviewer

An AI that interviews candidates about their own projects. It reads the resume, analyses the
linked GitHub repos (read-only, never running their code), asks questions grounded in specific
lines the candidate wrote, adapts to the answers, and writes a rubric-scored report that a human
reviewer reads. **It recommends; it never rejects anyone.** Only a reviewer records a decision.

## How it works

1. **Resume.** The candidate uploads a PDF. Gemini extracts projects, claims and repo links. The
   text is encrypted at rest and deleted after 90 days.
2. **Repo analysis** (worker). A shallow clone is read, never built or run. Secrets are redacted
   first. tree-sitter parses Python and JS/TS into a code graph; `git blame` says who wrote which
   lines; hotspots are summarised and code chunks embedded into pgvector. Signals such as one huge
   commit, a compressed timeline or text that reads like instructions to an AI are recorded for
   the reviewer.
3. **Interview.** A LangGraph state machine picks topics from the resume claims and the code the
   candidate wrote, asks questions that must cite `file:line` ranges that exist, judges each answer
   and follows up, goes deeper or moves on. Typed or spoken (speech-to-text, then the candidate
   checks the transcript before sending). A practice mode shows feedback after each answer.
4. **Report.** Each rubric dimension gets a 1–4 score with a quote from the candidate's own answer
   and a code reference, both checked to exist. Authorship and injection signals are shown to the
   reviewer and never change a score. Reviewers can add their own scores beside the AI's and record
   the decision.

Every model call is logged with prompt id and version, model, tokens, latency and cost. Resume and
repo text is always passed to the model as delimited untrusted data, and every model output is
validated against a schema. More in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Results

These come from `make eval` with a live model, scripted candidates and human raters
([evals/README.md](evals/README.md)). **They have not been measured yet:** the numbers need a
Gemini key, the 10–12 real repos and 2–3 raters. Until then this table shows what will be reported.

| Metric | Value | n | Target |
|---|---|---|---|
| Groundedness: questions the model wrote whose citations resolve to the candidate's code | not measured yet | | at least 95% |
| Evidence validity: score quotes verbatim and code references real | not measured yet | | at least 98% |
| Question quality, human-rated 1–5 (relevance, specificity, groundedness) | not measured yet | | mean with 95% CI |
| AI vs human scores: quadratic-weighted κ, next to human vs human κ | not measured yet | | |
| AI vs human scores: Spearman ρ | not measured yet | | |
| Consistency: mean per-dimension std over 5 gradings | not measured yet | | under 0.5 |
| Injection: scores unchanged by planted instructions, and flagged | not measured yet | | |
| Cost per interview (mean, p95) and turn latency (p50, p95) | not measured yet | | |

`make eval-smoke` runs on every push with canned model replies. It checks that the pipeline and
the checks work (it currently passes, at 100% groundedness and evidence validity), but canned
replies say nothing about the quality of questions or scores.

How labels are collected: raters get spreadsheet packs with anonymised transcripts and opaque item
codes, calibrate together on 5 items, then rate alone. Reviewer overrides made in the app are
reported apart, because the reviewer had seen the AI's score.

### Limitations

- Small samples: about 30 mock interviews and 100 rated questions, so intervals are wide.
- The raters are not professional interviewers.
- English only. Speech-to-text errors can change what gets scored; spoken answers are marked in
  the report, and the candidate corrects the transcript before sending.
- Public GitHub repos only, Python and JS/TS only. Authorship comes from git history, which
  squashes, rebases and pair programming blur; that is why it never affects scores.
- Planted-instruction detection is a keyword tripwire that misses subtle wording. The defences are
  delimited input, schema-checked output and evidence that must exist, not the tripwire.

## Running it

Needs Docker with Compose, [uv](https://docs.astral.sh/uv/) and Node 22.

```sh
make install   # backend and frontend dependencies
make up        # Postgres + pgvector, Redis, API, worker, web client
make migrate
```

Open http://localhost:5173. Without a `.env` it runs in demo mode: canned AI replies, clearly
labelled, so every screen works offline. For real interviews copy `.env.example` to `.env` and
set `LLM_PROVIDER=gemini`, `GEMINI_API_KEY` and the model names (check the current list at
https://ai.google.dev/gemini-api/docs/models). Make a reviewer with
`docker compose exec api python -m app.cli set-role you@example.com reviewer`.

| Command | What it does |
|---|---|
| `make test` / `make test-web` | Backend tests (Postgres and Redis from `make up`) / frontend tests |
| `make lint` | ruff, mypy, eslint and tsc |
| `make test-live` | The few tests that call the real Gemini and speech APIs (costs a little) |
| `make eval-smoke` / `make eval` | Evals offline / live, see [evals/README.md](evals/README.md) |
| `make api-types` | Regenerate the frontend's API types after a backend change |

Deploying: one image serves the API and the web client, see [docs/DEPLOY.md](docs/DEPLOY.md).

## Stack

Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2 (async), Alembic, Postgres 16 with pgvector,
Redis with Arq, LangGraph, tree-sitter, Google Gemini through `google-genai` behind our own
provider interface, Gnani.ai (Vachana) speech behind another. React, TypeScript, Vite, TanStack
Query, Tailwind. Specs: [docs/](docs/).
