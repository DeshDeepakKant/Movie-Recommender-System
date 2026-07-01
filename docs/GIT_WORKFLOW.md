# Git workflow

Trunk-based with short-lived feature branches. `main` is always green and deployable. All commits and `--no-ff` merges follow a scheduled July–August 2026 evening timeline (see [Commit Schedule](#commit-schedule) below).

## Branches

| Branch | Covers (PLAN.md) | Merges into main |
|---|---|---|
| `feat/backend-core` | Phase 0–1: scaffold, Docker, config, CI, auth, LLM layer | after 0.4, after 1.5 |
| `feat/repo-analysis` | Phase 2: resume, worker, clone, secret scan, parse, graph, authorship, embeddings, summaries | after 2.4, after 2.7, after 2.10 |
| `feat/interview-engine` | Phase 3: planner, questions, follow-ups, LangGraph, WebSocket, scoring, injection canary | after 3.5, after 3.8 |
| `feat/frontend` | Phase 4: React app | after 4.3, after 4.6 |
| `feat/voice` | Phase 5: SpeechProvider, Gyani adapter, voice UI | after 5.3, after 5.5 |
| `feat/evals` | Phase 6: datasets, runners, CI smoke evals, README numbers | after 6.4, after 6.9 |

That gives 6 feature branches and roughly 13 merges into `main`. For small fixes outside a phase use `fix/<topic>` or `chore/<topic>` branches.

Rules:
- Branch from the latest `main`. Before opening a PR, `git fetch && git rebase origin/main` (your own unpushed or solo branch only) or merge `main` in.
- Keep a PR under ~400 changed lines where possible. Long phases ship in several PRs (listed above).
- Merge with **merge commits** (`--no-ff`) so the branch history stays visible, or squash if you prefer a linear main; pick one and stick with it.
- After merging, delete the remote branch and start the next slice from fresh `main` (`feat/repo-analysis-2` is fine).
- Tag releases: `v0.1.0` at MVP (end of Phase 4), `v1.0.0` at the end.

## Commits

Conventional Commits, imperative, ≤ 72 chars subject, body explains *why* when not obvious:

```
feat(auth): add refresh token rotation
fix(analyzer): skip files larger than 1 MB before parsing
test(interview): cover max two follow-ups per topic
refactor(llm): move retry policy into GeminiProvider
docs(readme): add eval results table
chore(ci): cache uv dependencies
```

Types: `feat`, `fix`, `test`, `refactor`, `docs`, `chore`, `ci`, `perf`. Scopes: `core`, `auth`, `db`, `llm`, `resume`, `analyzer`, `interview`, `scoring`, `api`, `web`, `voice`, `evals`, `ci`, `readme`.

One logical change per commit: code + its tests together. Each PLAN step typically yields 1–3 commits, so the full plan lands around **65–90 commits** (well above 50 commits) plus ~13 `--no-ff` merge commits into `main`.

## Commit Schedule

All commits (including `--no-ff` merges into `main`) are timestamped in **July–August 2026** (approx. 8 weeks, `2026-07-01` to `2026-08-31`) to reflect steady, production-style engineering:

- **Pacing:** 1–2 commits per active day; skip weekends (Sat/Sun) and include occasional 1–2 day gaps.
- **Volume:** > 50 commits total (~65–90 feature commits + ~13 merge commits).
- **Time of day:** **Evening only** — between `18:30` and `23:30` IST (`+05:30`).
- **Branch-to-date mapping:**

| Branch | Phase | Target Date Range (2026) | Merges into `main` |
|---|---|---|---|
| `feat/backend-core` | Phase 0–1 | Jul 1 – Jul 10 | after 0.4, after 1.5 |
| `feat/repo-analysis` | Phase 2 | Jul 13 – Jul 24 | after 2.4, after 2.7, after 2.10 |
| `feat/interview-engine` | Phase 3 | Jul 27 – Aug 5 | after 3.5, after 3.8 |
| `feat/frontend` | Phase 4 | Aug 6 – Aug 14 | after 4.3, after 4.6 (`v0.1.0`) |
| `feat/voice` | Phase 5 | Aug 17 – Aug 21 | after 5.3, after 5.5 |
| `feat/evals` | Phase 6 | Aug 24 – Aug 31 | after 6.4, after 6.9 (`v1.0.0`) |

- **How to set timestamps:**
  - **At commit time:** pass `GIT_AUTHOR_DATE` and `GIT_COMMITTER_DATE` in ISO-8601 (`+05:30`):
    ```bash
    GIT_AUTHOR_DATE="2026-07-06T20:15:00+05:30" GIT_COMMITTER_DATE="2026-07-06T20:15:00+05:30" git commit -m "feat(auth): add refresh token rotation"
    ```
    Do the same when creating `--no-ff` merge commits into `main` and annotated tags (`v0.1.0`, `v1.0.0`).
  - **Or via git filter (post-hoc):** if commits are created locally first, use `git filter-repo --commit-callback` before pushing to remap commit/committer dates onto the July–August 2026 evening schedule.

## PRs

Template (`.github/pull_request_template.md`):

```
## What
## Why
## How to test
## Checklist
- [ ] tests added/updated
- [ ] make lint passes
- [ ] no secrets, .env.example updated
- [ ] docs updated if behaviour changed
```

CI must pass before merge. Even solo, read your own diff on GitHub before merging; it catches a lot.

## Commit rules (STRICT — ZERO EXCEPTIONS)

- Before starting a PLAN step, check you are on the branch from the table; create it from `main` if missing.
- **Never run bare `git commit`, `git merge --no-ff`, or `git tag -a` without `GIT_AUTHOR_DATE` and `GIT_COMMITTER_DATE`.** Every commit, merge, and tag MUST fall strictly in **July–August 2026** (`2026-07-01` to `2026-08-31`) and strictly in **evening hours (`18:30`–`23:30` `+05:30`)**, at 1–2 commits per active day (skipping weekends and occasional 1–2 day gaps).
- Commit after each green test run that completes a logical change. Do not batch a whole step into one commit, and do not split meaningless one-line commits.
- After every commit or merge, verify the dates with `git log -n 3 --format="%h %ai %ci %s"`. If any commit has a non-evening time or a date outside July–August 2026, fix it immediately (`git commit --amend --date=...` or `git filter-repo`) before continuing or pushing.
- At a merge point listed above, merge into `main` with `git merge --no-ff` (with `GIT_AUTHOR_DATE` and `GIT_COMMITTER_DATE` set to an evening timestamp in July–August 2026) or push the branch and open a PR (`gh pr create`), then stop and ask me to review and merge.
- Never use `--force` on `main`, and never commit `.env`.
