# AGENTS.md

Guidance for AI coding agents (Claude Code, Codex and others) working in this repository. `CLAUDE.md` only points here.

## What this is

Discovers local-government YouTube channels, ingests meeting transcripts, and lets users query them via a chat UI with citations back to the source video/timestamp. **Current pilot scope is Massachusetts only** — the seed data, import script, and discovery worker all default to `TARGET_STATE=MA` (`backend/app/config.py`). Expand scope by changing `TARGET_STATE` / passing `--state` or `--all-states` to the scripts.

Stack: FastAPI + SQLAlchemy (async) + Alembic + Postgres/pgvector on the backend; Next.js 15 (App Router) + Tailwind on the frontend; Agent.ai REST API and/or yt-dlp/whisper.cpp for data ingestion; OpenAI (optional) for embeddings and chat synthesis.

## Commands

### Setup

```bash
cp .env.example .env               # edit with real API keys; TARGET_STATE=MA is the default
docker compose up -d                # Postgres 16 + pgvector on :5432

cd backend
python3 -m venv .venv && source .venv/bin/activate
python -m pip install -e ".[dev,ingest]"
alembic upgrade head
uvicorn app.main:app --reload --port 8000

cd frontend
npm install
npm run dev                         # serves on :3001 (see package.json), API base set via NEXT_PUBLIC_API_BASE_URL
```

### Backend (run from `backend/` with the venv active)

```bash
ruff check .                        # lint (line-length 100, py312 target — see pyproject.toml)
pytest                              # API tests (auth, identity, the request-access throttle) + the transcribe_wav CLI tests
pytest -m "not db"                  # the same without the tests that need Postgres
alembic revision -m "..."           # new migration
alembic upgrade head                # apply migrations
```

The `db`-marked tests need the compose Postgres (`docker compose up -d` from the repo root). They drop and rebuild a separate `civic_meetings_test` database with `alembic upgrade head` (your dev data is never touched); `TEST_DATABASE_URL` overrides it, and the database name must end in `_test`. The suite never reads `.env` (a real `.env` can switch on paid APIs), so every setting is a default unless the test sets it through the `make_app(...)` fixture in `tests/conftest.py`. Beyond the `transcribe_wav.py` CLI, the ingestion workers and retrieval have no tests yet.

`tests/test_api_auth.py` pins the security boundaries: it lists every write route reachable without credentials and fails if the list differs from the allowlist in that file. If you add a route that changes data, either guard it or add it to that allowlist on purpose.

### Frontend (run from `frontend/`)

```bash
npm run lint
npm run build
npm run test:e2e                   # Playwright (Chromium); stubs the backend, starts its own dev server on :3001
```

### Data pipeline (run from `backend/` with the venv active, in order)

```bash
python scripts/generate_seed_data.py          # MA-only seed CSV (default); --state RI / --all-states for other scope
python -m scripts.import_jurisdictions         # load seed CSV into `jurisdictions` table
python -m scripts.import_channels              # Phase 1, free path: load a channel CSV (default data/ma_channels_manual.csv)
python -m workers.discover_channels            # Phase 1, Agent.ai path: find YouTube channels (resumable, respects TARGET_STATE)
python -m workers.fetch_videos                 # Phase 2a: pull video lists per channel
python -m workers.fetch_transcripts            # Phase 2b: pull captions (Agent.ai or youtube-transcript-api fallback)
python -m workers.transcribe_whisper_cpp       # Phase 2c: local whisper.cpp ASR fallback for videos with no captions
python -m workers.embed_chunks                 # Phase 3: chunk transcripts + embed (or tsvector-only if OpenAI disabled)
```

All workers are resumable/idempotent — they poll the DB for rows in a pending/incomplete status, claim a batch, and can be re-run safely. `discover_channels`, `fetch_videos`, `embed_chunks` and `transcribe_whisper_cpp` take `--limit` (the unit differs: jurisdictions, channels, videos, videos). `discover_channels` also takes `--max-requests` to cap Agent.ai API spend and `--no-retries` to skip `no_channel_found` retries; `fetch_videos` takes `--only-missing` and `--urls`; `embed_chunks` takes `--percent`.

Report what a database holds (places with a channel, videos, transcribed share, indexed chunks): `cd backend && python -m scripts.coverage_report` prints Markdown for the `TARGET_STATE` scope; `--state XX` and `--all-states` change it. It reads counts only.

The user docs are `README.md` and `docs/` (`architecture.md`, `configuration.md`, `bring-your-own-data.md`, `operating-safely.md`) plus `deploy/SELF_HOSTING.md`. When a setting, a worker option or a route changes, change the matching doc in the same commit.

## Architecture

### Ingestion pipeline (backend/discovery/, backend/workers/)

Multi-phase, resumable pipeline driven by status enums on `Jurisdiction` (`discovery_status`) and `Video` (`transcript_status`) in `backend/app/db/models.py`:

1. **`workers/discover_channels.py`** — for each pending jurisdiction, builds search queries (`discovery/query_templates.py`), searches YouTube/Google via `AgentAIClient`, fetches candidate channels, and scores them against the jurisdiction name/state (`discovery/scoring.py`). Above `CONFIDENCE_VERIFIED` (0.65) a channel is auto-verified; above `CONFIDENCE_REVIEW` (0.45) it's saved as `needs_review` for the admin endpoints; below that the jurisdiction is marked `no_channel_found`. Enforces a per-run `--max-requests` budget against Agent.ai and resets in-progress jurisdictions back to `pending` on rate-limit exhaustion so reruns pick up cleanly.
2. **`workers/fetch_videos.py`** / **`fetch_transcripts.py`** — pull video metadata and captions per channel. `fetch_transcripts` records `no_captions` only when YouTube says a video has none; a block or any other failure leaves it `pending` and a block stops the run (`CaptionFetchFailed`), so a blocked IP can never push the backlog into the whisper path. Controlled by `USE_AGENT_AI_FOR_VIDEOS` / `USE_AGENT_AI_FOR_TRANSCRIPTS`; when disabled (the default), falls back to `yt-dlp`/`youtube-transcript-api` so the pipeline runs without an Agent.ai budget.
3. **`workers/transcribe_whisper_cpp.py`** — local ASR fallback (`discovery/whisper_asr.py`, `discovery/ytdlp_helper.py`) for videos where no captions exist. Runs parallel download + transcribe worker pools (`--download-workers`, `--transcribe-workers`) with a `--max-minutes` budget; supports scoping to one jurisdiction/channel for spot runs.
4. **`workers/embed_chunks.py`** — chunks transcript segments into `TranscriptChunk` rows with both a `pgvector` embedding and a Postgres `tsvector`, so retrieval works with or without `USE_OPENAI_EMBEDDINGS`.

Every worker talks to Agent.ai through the single `AgentAIClient` (`backend/app/agent_ai/client.py`), which centralizes rate limiting (`AGENT_AI_RATE_LIMIT_PER_SEC`), 429 backoff/quota handling, and retry budgets — don't call the Agent.ai REST API directly from new code, extend this client.

### Retrieval + chat (backend/app/rag/, backend/app/api/)

- **`rag/retriever.py`** — `hybrid_retrieve()` is the single entry point: does vector similarity (`pgvector` cosine) + Postgres full-text (`tsvector`) search and merges by max score, falling back to keyword-only search when vectors are not enabled (`Settings.embeddings_enabled`: the flag is on **and** `OPENAI_API_KEY` is set) or embedding the query fails for any OpenAI error (rate limit, rejected key, network). `keyword_retrieve` wants every query word in one chunk first (`websearch_to_tsquery`); when nothing matches it relaxes to any word (terms joined by OR, ranked by `ts_rank`), except for a query that excludes a term. The hybrid query's own keyword leg stays strict.
- **`rag/synthesizer.py`** — `stream_answer()` builds a per-city prompt from retrieved chunks and streams from OpenAI chat, but always degrades gracefully to a deterministic `_extractive_answer()` (grouped excerpts, no LLM) when `USE_OPENAI_CHAT` is off, the key is missing, or the call raises. `build_citations()` collapses chunks to one citation per source video, anchored to the highest-scoring timestamp.
- **`api/chat.py`** — `POST /api/chat` (blocking) and `POST /api/chat/stream` (SSE: `meta` → `token`* → `done` events) both persist the user message before retrieval so history survives client disconnects, then persist the assistant reply + citations after. Chat identity comes from `get_current_identity` in `api/deps.py`, which returns an `Identity(key, verified_email)`. By default it is an anonymous per-browser UUID (`X-Anonymous-User-Id` header, minted by `frontend/src/lib/user.ts`); any value that is not a UUID is rejected with 400, so an email can never be claimed that way. If `CF_ACCESS_AUD` or `CF_ACCESS_TEAM_DOMAIN` is set the API switches to Access mode: every request needs a verified Cloudflare Access JWT, and the identity is the email inside it with `verified_email=True`. Only a verified email can use the `QUERY_LIMIT_BYPASS_EMAILS` exemption or be used as a reply-to address — never test the key's text for that. `QUERY_LIMIT` is per identity, so it is not a spend cap: a new browser ID starts a new count.
- **`api/admin.py`** — channel-review endpoints (list/patch `verification_status`), guarded by a shared secret in the `X-Admin-Token` header (`ADMIN_API_TOKEN`, compared with `hmac.compare_digest`). `main.py` only mounts this router when the token is set, so by default the routes do not exist and return 404; with a token set, a missing or wrong header returns 401. `Settings` rejects a token shorter than 32 characters at startup. The frontend does not proxy `/api/admin/*`; call the backend directly.
- **`api/request_access.py`** — `POST /api/request-access` emails the operator (via `notify/resend_client.py`, which only sends). The route owns the throttle: one email per identity per UTC day plus a global `REQUEST_ACCESS_DAILY_CAP`, claimed atomically in the `access_requests` table under a Postgres advisory lock, with the email sent only after the claim commits. It answers 204 whether or not it sent, claims and sends nothing unless both `RESEND_API_KEY` and `OWNER_NOTIFICATION_EMAIL` are set, and returns 503 if the database is down.
- **`main.py`** — `create_app()` builds the app from the current settings. `/docs`, `/redoc` and `/openapi.json` exist only when `ENABLE_API_DOCS=true`.

### Data model (backend/app/db/models.py)

`Jurisdiction` 1—N `GovernmentBody`; `Jurisdiction` M—N `YoutubeChannel` via `JurisdictionChannel` (a channel can serve multiple jurisdictions, e.g. a shared regional board); `YoutubeChannel` 1—N `Video` 1—N `TranscriptSegment` (raw timed captions) and `TranscriptChunk` (embedding + tsvector unit used for retrieval — separate from segments so chunk size can change without re-fetching transcripts). `Chat`/`ChatMessage` are keyed by the caller's identity key (an anonymous UUID, or a verified email in Access mode), not a jurisdiction. `AccessRequest` holds the request-access throttle state.

Migrations live in `backend/alembic/versions/`; `alembic upgrade head` from `backend/` applies them (`alembic.ini` + `alembic/env.py` read `DATABASE_URL` via the same `app.config.Settings`).

### Frontend (frontend/src/)

Next.js App Router, single-page chat UI: `app/page.tsx` composes `ChatSidebar` (chat list/history) and `ChatPanel` (message stream + `CitationCard` per source). `lib/api.ts` talks to the backend using `NEXT_PUBLIC_API_BASE_URL` and reads the SSE stream from `/api/chat/stream` directly with `fetch`. `lib/user.ts` mints/persists the anonymous user UUID in `localStorage`. `next.config.ts` rewrites `/api/*` to `BACKEND_URL` (default `http://127.0.0.1:8000`) so a deployed frontend can reach the API server-side. It forwards only the routes the UI calls (an allowlist in that file) and never `/api/admin/*`; a new route the UI needs must be added there. `providers.tsx` wires up TanStack Query.

Note: `frontend/AGENTS.md` warns that this repo pins a recent Next.js 15.x release that training data may not know — check the official docs for the pinned version (see `frontend/package.json`) before assuming a Next.js convention, and watch for deprecation notices.

## Config

All runtime config is a single `pydantic-settings` class, `backend/app/config.py:Settings`, reading `../.env` then `.env` relative to `backend/`. Every "use real API" behavior is an explicit boolean flag defaulting to `False` (`USE_AGENT_AI_FOR_VIDEOS`, `USE_AGENT_AI_FOR_TRANSCRIPTS`, `USE_OPENAI_EMBEDDINGS`, `USE_OPENAI_CHAT`) — the whole pipeline and chat flow is designed to run end-to-end on free/local fallbacks (yt-dlp, youtube-transcript-api, whisper.cpp, Postgres full-text search) with paid APIs opt-in per stage. When adding a new external-API-backed feature, follow this pattern: gate it behind a settings flag and provide a non-API fallback rather than making the key required.

The same rule applies to anything that widens what the API exposes: add it as a `Settings` field whose default is the safe choice, and document it in `.env.example` with a placeholder value. The access-control settings are:

- `ADMIN_API_TOKEN` (default empty) — empty means the admin router is not mounted at all. A non-empty value shorter than 32 characters fails settings validation, so the API, the workers and Alembic refuse to start; the error never echoes the value (`hide_input_in_errors`).
- `ENABLE_API_DOCS` (default `false`) — interactive docs and the OpenAPI schema.
- `CF_ACCESS_TEAM_DOMAIN` / `CF_ACCESS_AUD` (default empty) — set both to require a verified Cloudflare Access login; setting only one fails closed (every request is 401).
- `QUERY_LIMIT` (default 10) and `QUERY_LIMIT_BYPASS_EMAILS` (default empty; honored only for a verified Access email).
- `RESEND_API_KEY`, `OWNER_NOTIFICATION_EMAIL` (both default empty), `RESEND_FROM_EMAIL` and `REQUEST_ACCESS_DAILY_CAP` (default 20) — the request-access email is off unless both the key and the recipient are set.

The whisper.cpp fallback for videos with no captions is configured by `WHISPER_CLI_PATH` and `WHISPER_MODEL_PATH` (both default empty): empty means `whisper-cli` on `PATH` and `data/models/ggml-base.en.bin`. Do not put a machine-specific path in a default; `tests/test_portability.py` pins the lookup.

Never put a real address, hostname or key in a default or in an example file; use placeholders such as `you@example.com`.
