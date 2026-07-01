# AI Interviewer: Architecture (v2, Gemini + FastAPI + pgvector)

An AI that interviews candidates about their own projects. It reads the resume, analyses the linked repos read-only, runs an adaptive interview grounded in `file:line` evidence, and produces a scored report that a human reviews. It recommends and never auto-rejects.

**What changed from v1:** Gemini is the default LLM (still behind a provider-agnostic layer), voice is a first-class but pluggable component using the "Gyani AI" API, auth is JWT in FastAPI, and pgvector is the only vector store.

## 1. Components

| Component | Responsibility | Tech |
|---|---|---|
| Web UI | Sign-in, upload, project/repo confirmation, live interview (text or voice), report, reviewer dashboard | React + TS + Vite |
| API | Auth, REST + WebSocket, rate limits | FastAPI, JWT (access 15 min, refresh 7 days) |
| Resume Parser | PDF → text → projects, skills, claims, links | pdfplumber, Gemini structured output |
| Job Queue | Repo analysis off the request path | Redis + Arq |
| Repo Analyzer (worker) | Clone, secret scan, parse, code graph, authorship, hotspots, summaries, embeddings | git, gitleaks, tree-sitter, Gemini |
| Knowledge Store | Relational data, code graph, chunks + embeddings | Postgres 16 + pgvector (HNSW index) |
| Interview Engine | Stateful ask → answer → evaluate → follow-up loop | LangGraph |
| Scoring Engine | Rubric scores with transcript quote + `file:line` | Gemini structured output |
| LLM Gateway | `LLMProvider` / `EmbeddingProvider` interfaces, retries, JSON validation, cost metering | `google-genai`; `FakeLLMProvider` for tests |
| Voice Gateway | `SpeechProvider` interface: `transcribe()` and `synthesize()` | "Gyani AI" adapter + `FakeSpeechProvider` |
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
    API <--> VG[Voice Gateway<br/>Gyani AI adapter]
```

## 3. End-to-end flow

1. **Sign up / log in** (JWT). Role `candidate` by default; `reviewer` set by an admin.
2. **Ingest:** upload PDF or paste GitHub links. Parser returns `projects[]`, `skills[]`, `claims[]`, `links[]`, all stored as untrusted text.
3. **Match:** each project is linked to a repo by URL, else by fuzzy name/README match. Candidate confirms links and their git author emails.
4. **Analyse (async):** one Arq job per repo (section 4). UI polls `GET /repos/{id}`.
5. **Plan:** topic plan from claims, the candidate's hotspots and stack gaps.
6. **Interview:** state machine (section 5) over WebSocket. In voice mode the browser records audio per answer, the API transcribes via `SpeechProvider`, and questions are synthesised to audio.
7. **Score:** per rubric dimension: score, confidence, quote, `file:line`.
8. **Review:** reviewer overrides scores and sets the decision. Overrides are saved as eval labels.

## 4. Repo-analysis pipeline

```
clone (shallow, size cap) → secret scan + redact → language detect → tree-sitter parse
  → code graph → git authorship → hotspot ranking → chunk + embed → summaries
  → claim-to-code matching
```

- **Clone:** `git clone --filter=blob:limit=1m --no-checkout` then checkout, caps: 200 MB, 5,000 files, 2,000 commits. Skip `node_modules`, `dist`, `build`, `.venv`, lockfiles, minified files, binaries, notebook outputs. Set `GIT_TERMINAL_PROMPT=0` and disable hooks (`-c core.hooksPath=/dev/null`).
- **Secret scan:** gitleaks over the working tree. Matches replaced by `[REDACTED_SECRET]` before any embed/summarise/store.
- **Code graph:** nodes `file`, `class`, `function`; edges `imports`, `calls`, `defines`. Postgres adjacency tables; no graph DB.
- **Authorship:** `git log --numstat` + `git blame --line-porcelain`, matched against the candidate's confirmed emails. Signals (soft, with explanation): single huge initial commit, very compressed timeline, high similarity to a known template README. Never part of the score.
- **Hotspots:** `authored_share × call-graph degree × size/complexity`, top 20 per repo.
- **Chunking:** one chunk per function/class (fallback: 60-line windows), with `path`, `start_line`, `end_line`, `authored_share`. Embedded with Gemini embeddings into `vector(N)` where N = `EMBED_DIM`.
- **Summaries:** bottom-up (function → file → repo), cached by content hash.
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

State: `topics[]` (status, depth, evidence ids), `difficulty` L1–L4, `turns[]`, `followups_used`, `time_left_s`, `token_budget_left`, `mode` (`interview` | `practice`). State is checkpointed to Postgres after each node so a dropped WebSocket can resume.

Branching is decided by the follow-up JSON (`next_action`), not free text, so it is deterministic and unit-testable with the fake LLM.

## 6. LLM layer (provider-agnostic)

```python
class LLMProvider(Protocol):
    async def generate_json(self, *, prompt_id: str, system: str, user: str,
                            schema: type[BaseModel], model_tier: Literal["fast","strong"],
                            temperature: float = 0.2) -> LLMResult[BaseModel]: ...
class EmbeddingProvider(Protocol):
    async def embed(self, texts: list[str], task: Literal["document","query"]) -> list[list[float]]: ...
```

- `GeminiProvider` uses `google-genai` with `response_mime_type="application/json"` and `response_schema` from the Pydantic model, then re-validates with Pydantic.
- Tiers: `fast` for summaries and parsing, `strong` for questions, follow-ups and scoring. Model IDs come from env.
- Retries: exponential backoff on 429/5xx; one repair retry on schema failure.
- Every call writes an `llm_calls` row (prompt id/version, model, tokens in/out, cost, latency, interview id).
- Use Gemini context caching for the stable prefix (system prompt + rubric + repo summary) once the MVP works; it is an optimisation, not a dependency.

## 7. Voice layer ("Gyani AI")

```python
class SpeechProvider(Protocol):
    async def transcribe(self, audio: bytes, mime: str, language: str = "en-IN") -> Transcript: ...
    async def synthesize(self, text: str, voice: str | None = None) -> AudioBlob: ...
```

- **Confirm the API before coding the adapter.** The name "Gyani AI" may refer to Gnani.ai (Indian-language STT/TTS; it has a `gnani-vachana` Python client on PyPI). Check the docs for your key: auth header, batch vs streaming endpoints, accepted audio formats, sample rate, languages, rate limits. Record findings in `docs/VOICE_PROVIDER.md`.
- MVP voice is **turn-based** (record answer → upload → transcribe), not full-duplex streaming. Streaming is a stretch goal.
- Store transcript text and confidence; raw audio is deleted after transcription unless the candidate opts in.
- Scoring uses the transcript only. The rubric explicitly ignores accent, fluency and filler words; low STT confidence is shown to the reviewer.

## 8. Production concerns

- **Sandboxing:** worker container runs as non-root, read-only root FS except a tmp workdir, CPU/mem/time limits, no code execution. Repo checkout deleted after analysis.
- **Prompt injection:** untrusted text in delimited blocks; no tools that act on the outside world; schema-validated outputs; a canary detector flags text like "ignore previous instructions" and records it as a signal.
- **PII:** resumes encrypted at rest (Fernet with key from env), retention TTL, candidate can delete their data.
- **Authz:** candidates see only their own data and never reviewer notes.
- **Cost:** per-interview token budget with a hard stop; costs computed from a price table in config.
- **Fairness:** scores reflect demonstrated understanding; authorship never scores; human makes every decision; README lists limitations (private repos, pair-programmed work, non-English comments, STT errors on accents).
