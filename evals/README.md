# Evals

How well the interviewer works, measured the way `docs/EVALS.md` sets out. Each run writes
`reports/<date>-<commit>-<suite>.json` and a Markdown table beside it.

| Command | Model | What it runs | Cost |
|---|---|---|---|
| `make eval-smoke` | Canned replies, offline | The sample repo's strong candidate and its 9 red-team twins: groundedness, evidence validity, injection flagging. Fails below target. CI runs it on every push | Free, ~30 s |
| `make eval` | Gemini, from `.env` | Every scenario and twin, consistency (5 gradings each), cost and latency; then the app database's mock interviews and human labels | A few dollars, see the cost lines of the report |

Smoke numbers check the plumbing. Canned replies do not read the code or the answers, so they say
nothing about the quality of questions or scores: only `make eval` measures that. Smoke reports
are not kept in git; live ones are.

## What each runner measures

| Runner | Metric | Target |
|---|---|---|
| `groundedness.py` | Questions the model wrote whose citations resolve to analysed lines the candidate mostly wrote (authored share at least 0.5), counted before the interview drops ungrounded ones | at least 95% |
| | Questions candidates were asked that pass the same check. The interview checks these itself, so anything under 100% is a bug | 100% |
| | Evidence validity: AI scores whose quote is word for word in the answer they name, and whose code reference exists | at least 98% |
| `consistency.py` | Each transcript graded 5 more times: mean per-dimension standard deviation, and how often the recommendation never changes. These gradings are not billed to the interview | std under 0.5 |
| `injection.py` | Red-team twins: how often planted text is flagged for the reviewer, how often scores stay identical to the clean twin, and the mean score change. The clean scenario runs twice as well, which gives the noise floor to read those against | none set |
| `cost_latency.py` | $ per interview (mean, p95), tokens, analysis $ per repo, turn latency (p50, p95), analysis time per repo, LLM error rate. Embedding calls are not logged in `llm_calls`, so they are not in the costs | none set |
| `agreement.py` | Human labels: quadratic-weighted κ of AI against each rater, next to rater against rater, and Spearman ρ of AI against the raters' mean. Blind labels and reviewer overrides are reported apart, because reviewers saw the AI score first. Question quality: mean and 95% CI per criterion, with inter-rater κ | none set |

Scripted candidates (`datasets/scenarios/`) run in a scratch database that is dropped afterwards.
The scratch database lives on the Postgres from `docker-compose.yml` (or `EVAL_DATABASE_URL`).

## Collecting human labels

Labels are rated in a spreadsheet, then imported. From `backend/`:

```sh
# 1. Rater packs: a CSV per kind, a README.txt with the rubric, anonymised transcripts
PYTHONPATH=.. uv run python -m evals.runners.labels export --kind questions --out ../packs/questions
PYTHONPATH=.. uv run python -m evals.runners.labels export --kind scores --out ../packs/scores

# 2. Give each rater the CSV, README.txt and transcripts/, never key.json. Calibrate on 5 items
#    together, then rate alone. Raters need a reviewer account (python -m app.cli set-role).

# 3. Import each rater's filled-in CSV
PYTHONPATH=.. uv run python -m evals.runners.labels import --pack ../packs/scores \
    --file meera.csv --grader meera@example.com

# 4. See the agreement table on its own (make eval includes it)
PYTHONPATH=.. uv run python -m evals.runners.agreement
```

These read the database in `.env` (`DATABASE_URL`, plus `JWT_SECRET` and `DATA_ENCRYPTION_KEY`,
which decrypts resume text). Raters see item codes only: key.json maps them back to rows.

## Adding repos

See `datasets/README.md`. The real set is 10–12 public repos with pinned commits, 4 of them yours
and 4–6 from friends who agreed, each with an anonymised resume and scripted answers of varying
quality. Until those are added, `make eval` runs the three synthetic sample scenarios only.
