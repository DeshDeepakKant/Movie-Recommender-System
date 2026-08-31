# AI Interviewer: Architecture (v2, Gemini + FastAPI + pgvector)

An AI that interviews candidates about their own projects. It reads the resume, analyses the linked repos read-only, runs an adaptive interview grounded in `file:line` evidence, and produces a scored report that a human reviews. It recommends and never auto-rejects.

**What changed from v1:** Gemini is the default LLM (still behind a provider-agnostic layer), voice is a first-class but pluggable component using Gnani.ai's Vachana API (the spec's "Gyani AI"), auth is JWT in FastAPI, and pgvector is the only vector store.

## 1. Components

| Component | Responsibility | Tech |
|---|---|---|
| Web UI | Sign-in, upload, project/repo confirmation, live interview (text or voice), report, reviewer dashboard | React + TS + Vite |
| API | Auth, REST + WebSocket, rate limits | FastAPI, JWT (access 15 min, refresh 7 days) |
| Resume Parser | PDF → text → projects, skills, claims, links | pdfplumber, Gemini structured output |
| Job Queue | Resume parsing, repo analysis and scoring off the request path; cron clean-ups | Redis + Arq |
| Repo Analyzer (worker) | Clone, secret scan, parse, code graph, authorship, hotspots, summaries, embeddings | git, regex secret scanner, tree-sitter, Gemini |
| Knowledge Store | Relational data, code graph, chunks + embeddings | Postgres 16 + pgvector (HNSW index) |
| Interview Engine | Stateful ask → answer → evaluate → follow-up loop | LangGraph + `langgraph-checkpoint-postgres` |
| Scoring Engine | Rubric scores with transcript quote + `file:line` | Gemini structured output |
| LLM Gateway | `LLMProvider` / `EmbeddingProvider` interfaces, retries, JSON validation, cost metering | `google-genai`; `FakeLLMProvider` for tests |
| Voice Gateway | `SpeechProvider` interface: `transcribe()` and `synthesize()` | Gnani.ai (Vachana) adapter + `FakeSpeechProvider` |
| Eval Harness | Offline metrics | pytest + scripts in `evals/` |
| Observability | Per-call log of model, tokens, cost, latency | `llm_calls` table + structured logs (OpenTelemetry optional, later) |

## 2. System diagram

```mermaid
flowchart LR
    U[Candidate / Reviewer<br/>React] -->|REST + WS, JWT| API[FastAPI]
    U -->|mic audio| API
    API --> RP[Resume Parser]
    RP --> DB[(Postgres + pgvector)]
    API -->|enqueue| Q[[Redis / Arq]]
    Q --> RA

    subgraph WORKER[Analyzer worker: no code execution, size + time caps]
        RA[Clone] --> SEC[Secret scan + redact]
        SEC --> TS[tree-sitter parse]
        TS --> CG[Code graph]
        RA --> GA[Git authorship]
        CG --> HS[Hotspots]
        GA --> HS
        HS --> SUM[Summaries + embeddings]
    end
    SUM --> DB
    CG --> DB

    API <--> IE[Interview Engine<br/>LangGraph]
    IE <-->|pgvector retrieval| DB
    IE --> SC[Scoring Engine]
    SC --> DB

    RP & SUM & IE & SC --> LLM[LLM Gateway<br/>Gemini adapter]
    API <--> VG[Voice Gateway<br/>Gnani Vachana adapter]
```

## 3. End-to-end flow

1. **Sign up / log in** (JWT). Role `candidate` by default; `reviewer` set by an admin (`python -m app.cli set-role <email> reviewer`; there is no API for it).
2. **Ingest:** upload a PDF (parsed by an Arq job), or add a project by hand with its GitHub link. Parser returns `projects[]`, `skills[]`, `claims[]`, `links[]`, all stored as untrusted text.
3. **Match:** each project is linked to a repo by its own URL, else by fuzzy name match against the resume's GitHub links. Candidate confirms or changes links and sets their git author emails.
4. **Analyse (async):** one Arq job per repo (section 4). UI polls `GET /projects`, which includes each repo's status and stage.
5. **Plan:** topic plan from claims, the candidate's hotspots and stack gaps.
6. **Interview:** state machine (section 5) over WebSocket. In voice mode the browser records each answer and uploads it to `POST /voice/transcribe`; the candidate checks the transcript and sends it as the answer. Questions are read aloud through `POST /voice/synthesize`.
7. **Score:** an Arq job after the interview ends. Per rubric dimension: score, confidence, quote, `file:line`. Dimensions the interview did not cover are left out.
8. **Review:** reviewer overrides scores and sets the decision. Overrides are saved as eval labels.

## 4. Repo-analysis pipeline

```
clone (shallow, size cap) → secret scan + redact → language detect → tree-sitter parse
  → code graph → git authorship → hotspot ranking → chunk + embed → summaries
  → claim-to-code matching
```

- **Clone:** public GitHub URLs only. Shallow clone, no partial clone: `git clone --no-checkout --depth=2000 --single-branch --no-tags --no-recurse-submodules`, then check out only regular files (no symlinks or submodules). Caps: 200 MB (download and checkout), 5,000 files, 2,000 commits, 5 min. Skip dependency, build and cache dirs (`node_modules`, `dist`, `build`, `.venv`, ...), lockfiles, notebooks, generated and minified files, binaries, files over 1 MB. Git runs with no user or system config, `GIT_TERMINAL_PROMPT=0`, hooks disabled (`-c core.hooksPath=/dev/null`).
- **Secret scan:** a regex scanner (`secret_scan.py`) over every file as it is read. Matches replaced by `[REDACTED_SECRET]` (line count unchanged) before any embed/summarise/store.
- **Code graph:** nodes `file`, `class`, `function`; edges `imports`, `calls`, `defines`. Postgres adjacency tables; no graph DB.
- **Authorship:** `git log --numstat` + `git blame --porcelain`, matched against the candidate's confirmed emails (the account email until they set some). Signals (soft, with explanation): no commit matches the candidate's emails, single huge initial commit, very compressed timeline, high similarity to a known template README. Never part of the score.
- **Hotspots:** `authored_share × call-graph degree × size/complexity`, top 20 per repo.
- **Chunking:** one chunk per function/class up to 120 lines (larger ones split), other code and config in 60-line windows, with `path`, `start_line`, `end_line`, `authored_share`. README and other prose files (`.md`, `.rst`) are not chunked, so they are never evidence. At most 3,000 chunks per repo, the candidate's own code first. Embedded with Gemini embeddings into `vector(N)` where N = `EMBED_DIM`.
- **Summaries:** only the hotspots and their files (up to 10) are summarised, then the repo (from those plus the README and file list). Cached in `summary_cache` by input hash, prompt version and model tier.
- **Claim matching:** each claim → supporting chunks (vector search + keyword) or `unverified` (probe in interview).

## 5. Interview state machine (LangGraph)

```mermaid
stateDiagram-v2
    [*] --> Plan
    Plan --> AskQuestion: topics + difficulty L1
    AskQuestion --> Validate
    Validate --> AskQuestion: no citation / not candidate code (max 2 retries)
    Validate --> AwaitAnswer
    AwaitAnswer --> EvaluateAnswer: answer (text or transcribed)
    AwaitAnswer --> Wrap: timeout / candidate ends
    EvaluateAnswer --> FollowUp: shallow (max 2 per topic)
    EvaluateAnswer --> RaiseDifficulty: strong
    EvaluateAnswer --> NextTopic: covered / stuck
    FollowUp --> AwaitAnswer
    RaiseDifficulty --> AskQuestion
    NextTopic --> AskQuestion: coverage < target, time + budget left
    NextTopic --> Wrap: done
    Wrap --> Score --> [*]
```

In code the nodes are `plan`, `ask` (generates and validates the question; a topic with no valid question after 3 tries is skipped), `await_answer` (a LangGraph interrupt), `evaluate`, `follow_up` and `wrap`. Harder questions and new topics go back to `ask`. Scoring is an Arq job queued once `wrap` runs.

State: `topics[]` (id, kind, title, claim, chunk ids), `position`, `difficulty` L1–L4, `questions_on_topic`, `followups_used`, `turn_count`, `tokens_used`, `topics_covered`, the current `question`, `reply` and `feedback`. Time left and the token budget are read from the `interviews` row. State is checkpointed to Postgres after each node by `langgraph-checkpoint-postgres` (thread id = interview id), so a dropped WebSocket or restarted server can resume. Turn ids are uuid5 of (interview id, turn index), so a re-run node cannot create a second turn.

Branching is decided by the follow-up JSON (`next_action`), not free text, so it is deterministic and unit-testable with the fake LLM. Code has the last word: a follow-up past 2 per topic, or `harder` at L4 or after 3 questions on a topic, becomes `next_topic`.

## 6. LLM layer (provider-agnostic)

```python
class LLMProvider(Protocol):
    async def generate_json[T: BaseModel](self, *, prompt_id: str, system: str, user: str,
                            schema: type[T], model_tier: Literal["fast","strong"],
                            temperature: float = 0.2,
                            context: CallContext | None = None) -> LLMResult[T]: ...
class EmbeddingProvider(Protocol):
    async def embed(self, texts: Sequence[str], task: Literal["document","query"]) -> list[list[float]]: ...
    async def verify_dimension(self) -> None: ...  # worker startup: vectors must fit EMBED_DIM
```

- `GeminiProvider` uses `google-genai` with `response_mime_type="application/json"` and `response_json_schema` (the Pydantic model's JSON Schema), then re-validates with Pydantic.
- Tiers: `fast` for summaries and parsing, `strong` for questions, follow-ups and scoring. Model IDs come from env.
- Retries: the SDK's exponential backoff on 408/429/5xx and network errors; one repair retry on schema failure.
- Every attempt writes an `llm_calls` row (prompt id/version, model, tokens in/out, cost, latency, ok/error, and the interview or repo id from `CallContext`).
- Use Gemini context caching for the stable prefix (system prompt + rubric + repo summary) once the MVP works; it is an optimisation, not a dependency, and is not used yet.

## 7. Voice layer (Gnani.ai Vachana)

```python
class SpeechProvider(Protocol):
    async def transcribe(self, audio: bytes, mime: str, language: str = "en-IN") -> Transcript: ...
    async def synthesize(self, text: str, voice: str | None = None) -> AudioBlob: ...
    async def aclose(self) -> None: ...
```

- The spec's "Gyani AI" is Gnani.ai's Vachana API. The adapter is `backend/app/voice/gyani.py`; `VOICE_PROVIDER` picks `gyani`, `fake` or `off`. API facts and open questions are in `docs/VOICE_PROVIDER.md`.
- MVP voice is **turn-based** (record answer → upload → transcribe → candidate checks the text → send), not full-duplex streaming. Streaming is a stretch goal.
- Raw audio is never stored: it exists only during the transcribe request. The turn keeps the checked transcript as its text, `spoken = true` and `stt_confidence`, which is null when the provider reports none (Vachana does not).
- Scoring uses the transcript only. The rubric explicitly ignores accent, fluency and filler words; the report shows which answers were spoken, and low STT confidence (below 0.7, when reported) becomes a signal for the reviewer.

## 8. Production concerns

- **Sandboxing:** worker container runs as non-root, read-only root FS except a tmp workdir, CPU/mem/time limits, no code execution. Repo checkout deleted after analysis.
- **Prompt injection:** untrusted text in delimited blocks; no tools that act on the outside world; schema-validated outputs; a canary detector flags text like "ignore previous instructions" and records it as a signal.
- **PII:** resumes encrypted at rest (Fernet with key from env), retention TTL (90 days by default, removed by a daily cron job), candidate can delete their data (`DELETE /api/v1/me/data`, which also clears LangGraph's checkpoints).
- **Authz:** candidates see only their own data and never reviewer notes.
- **Cost:** per-interview token budget with a hard stop; costs computed from a price table in config.
- **Fairness:** scores reflect demonstrated understanding; authorship never scores; human makes every decision; README lists limitations (private repos, pair-programmed work, non-English comments, STT errors on accents).
