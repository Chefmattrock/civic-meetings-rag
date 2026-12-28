# Civic Meetings

Local governments record their meetings and post them on YouTube. The recordings run for hours, almost nobody indexes them, and the decisions in them affect zoning, schools, parking and budgets. Civic Meetings finds those channels, turns the recordings into text, and lets you ask questions in plain language. Every answer comes with citations that open the source video at the moment it was said, so you can check it.

It is built to be run by anyone. The whole pipeline works end to end with no paid account: search is by keyword, answers are grouped excerpts, and speech-to-text runs on your own machine. Paid services (OpenAI for vector search and written answers, Agent.ai for channel discovery) are opt-in extras.

This repository is a published snapshot: the source of truth is a private working repository, and each release is one commit here. Issues are welcome; a fix lands in the next release.

## How it works

```
 places + channels (CSV)                         YouTube
        │                                           │
        ▼                                           ▼
 import ──► jurisdictions ──► fetch_videos ──► videos ──► fetch_transcripts ──► captions
                  │            (yt-dlp)         (pending)    (no key needed)         │
                  └── channels                      │                              ▼
                                                    └─► no captions ──► whisper.cpp (local)
                                                                                   │
                       transcript segments (timed text) ◄────────────────────────┘
                                   │
                                   ▼  embed_chunks
                  chunks: Postgres full-text index  +  optional vector embedding
                                   │
   question ──► FastAPI ──► hybrid retrieval ──► answer + citations ──► Next.js chat UI
```

- **Resumable, status-driven workers.** Ingestion is a chain of small workers. Each reads a status column (`pending`, `success`, `no_captions`, `failed`), claims a batch of unfinished rows, does its job and records the result. Progress lives in Postgres, not in a process, so a worker can be stopped at any point and rerun, and running a step twice is harmless.
- **Hybrid retrieval with graceful fallbacks.** A question is matched against transcript chunks by keyword (Postgres full-text search) and, if you enable it, by meaning (pgvector). The two result lists are merged. If embeddings are off, have no key, or the embedding call fails for any reason, retrieval falls back to keyword search alone instead of failing. The keyword search prefers chunks that contain every word of the question and, when none does, relaxes to chunks that contain any of them, so a plain-language question still finds something to cite.
- **Answers you can check.** Each chunk keeps the timestamp of its first line, so a citation opens the video at the start of the passage that matched, which is a minute or so of speech, close to where the topic comes up. With a language model on, the answer is written from the retrieved text; with it off, the answer is the best excerpts, grouped by meeting.
- **Every paid API is opt-in, with a free path.** No service is required:

  | Capability | Free (default) | Optional |
  |---|---|---|
  | Find channels | a CSV you write | Agent.ai discovery |
  | List videos, get captions | `yt-dlp`, `youtube-transcript-api` | Agent.ai |
  | Videos with no captions | `whisper.cpp` on your machine | |
  | Search | keyword | adds OpenAI vector search |
  | Answers | grouped excerpts | OpenAI written answers |

- **Secure by default.** The admin API does not exist unless you set a token, the interactive API docs are off, anonymous visitors can only touch their own chats, and a test fails if a new unauthenticated write route appears unnoticed. See [operating safely](docs/operating-safely.md).

Stack: Python 3.12+, FastAPI, SQLAlchemy, Alembic, PostgreSQL 16 with pgvector, Next.js 15, Tailwind CSS.

## Pilot results

A one-person pilot ran this pipeline over Massachusetts. As of 2026-12-16, the pilot's database held, for that state: 524 places (cities, towns, census-designated places and counties), of which 221 had a YouTube channel, 218 had at least one meeting video and 35 had at least one transcribed video; 9,039 meeting videos from 199 channels, of which 1,085 (12.0%) were transcribed and indexed into 25,336 searchable chunks. These numbers come from `python -m scripts.coverage_report`, run against that database; run it against yours to get the same table. They show how far a single machine got with free tools. They say nothing about how accurate the answers are.

**The 12% is a floor, not a measure of how many meetings have captions.** The pilot database records 7,942 of the other videos as `no_captions`, but a spot check of 43 of them found English captions on YouTube for 42. The pilot ran an earlier version of the caption worker that recorded a YouTube block as "no captions", and once YouTube started blocking the pilot's network most of the backlog was marked that way. This release no longer does that (see [bring your own data](docs/bring-your-own-data.md)), and the pilot's rows have not been repaired.

**Verify it yourself.** The quick start below ends in a cited answer. It was last run on 2026-12-16, from a fresh container with no paid keys and no access to the author's files. YouTube was blocking caption requests from the test network that day, so that run took its transcripts from the local `whisper.cpp` path ([configuration](docs/configuration.md)), not from captions. The caption path has unit tests but was not run end to end that day.

## Quick start

You need Docker with Compose v2 (`docker compose`, and port 5432 free), Python 3.12 or newer, Node.js 20 or newer, and `git`. It runs on Linux and macOS (use WSL on Windows). Clone this repository and run step 1 from its root; the steps below are the whole free path.

**1. Configure and start the database.**

```bash
cp .env.example .env            # the defaults need no keys
docker compose up -d            # Postgres 16 + pgvector on localhost:5432
```

**2. Set up the backend** (a virtualenv, because the ingestion workers run from it).

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
python -m pip install -e ".[ingest]"       # includes yt-dlp
alembic upgrade head
```

**3. Load the Massachusetts example and take one channel through the pipeline.** The repository ships a list of 524 Massachusetts places and two files of real public channels (`data/ma_channels_manual.csv`, 28 channels, which `import_channels` loads by default and which includes the Lowell channel below, and `data/ma_channels_batch2.csv`, 6 more). [Bring your own data](docs/bring-your-own-data.md) explains the files, loading the 6, and using another state.

```bash
python -m scripts.import_jurisdictions
python -m scripts.import_channels

CHANNEL=https://www.youtube.com/@CityOfLowell
python -m workers.fetch_videos --urls "$CHANNEL"        # list its recent meetings
python -m workers.fetch_transcripts --limit 10          # captions for ten of them
python -m workers.embed_chunks                          # build the search index
```

Ten videos are only a first taste: if none of them has captions the index will be empty, so run `fetch_transcripts` again with a larger `--limit`. A video YouTube has no captions for is marked `no_captions`, which is normal. To transcribe those yourself, install `ffmpeg` and `whisper.cpp` and follow [configuration](docs/configuration.md). If instead the worker stops with "YouTube is blocking caption requests", YouTube is refusing your network (common on cloud servers, or after many requests from one address): nothing is lost, the videos stay `pending`, and [bring your own data](docs/bring-your-own-data.md) says what to do.

**4. Start the API and the web app** (two terminals).

```bash
# in backend/, virtualenv active
uvicorn app.main:app --port 8000
```

```bash
# in frontend/
npm install
npm run dev                                   # http://localhost:3001
```

Open `http://localhost:3001/chat` and ask about something said in the meetings you loaded. Or use the API directly:

```bash
curl -s http://localhost:8000/api/chat \
  -H 'Content-Type: application/json' \
  -H "X-Anonymous-User-Id: $(python3 -c 'import uuid; print(uuid.uuid4())')" \
  -d '{"message": "What did the board say about the budget?"}'
```

The reply holds an `answer` and a list of `citations`, each with the video, the timestamp and a link that opens it at that moment. The shape of a reply on the free path (keyword search, no language model), abridged, with one transcribed video loaded:

```json
{"answer": "Found relevant discussion in 1 jurisdiction: **Providence, RI** — Providence City Council Year in Review 2024 (at 0:00) > In 2024 the Providence City Council accomplished amazing things. ...",
 "citations": [{"video_title": "Providence City Council Year in Review 2024", "timestamp": "0:00",
                "video_url_ts": "https://www.youtube.com/watch?v=55e6n8zdtuo&t=0s", "...": "..."}],
 "queries_used": 1, "queries_remaining": 9}
```

**Running the tests.** `cd backend && pip install -e ".[dev]" && pytest` (the tests marked `db` use the Postgres from step 1; `pytest -m "not db"` skips them). `cd frontend && npm run lint && npm run build && npm run test:e2e` for the web app (run `npx playwright install chromium` once first; the end-to-end tests start their own server on port 3001, so stop `npm run dev` before running them).

## Run it for real

[`deploy/SELF_HOSTING.md`](deploy/SELF_HOSTING.md) covers a small Linux server: the API in a container, the frontend, where the ingestion workers run, upgrades and backups. [`docs/operating-safely.md`](docs/operating-safely.md) covers what to set before you put it on the internet, including why `QUERY_LIMIT` is not a spend control.

## Documentation

| | |
|---|---|
| [`docs/architecture.md`](docs/architecture.md) | The pipeline, retrieval, the data model and the design choices in detail. |
| [`docs/configuration.md`](docs/configuration.md) | Every setting, its default and its free fallback, and the optional tools. |
| [`docs/bring-your-own-data.md`](docs/bring-your-own-data.md) | The CSV formats, using another state, and running the workers. |
| [`docs/operating-safely.md`](docs/operating-safely.md) | Access, the admin API, spending, secrets, upgrades. |
| [`deploy/SELF_HOSTING.md`](deploy/SELF_HOSTING.md) | Putting it on a server. |
| [`AGENTS.md`](AGENTS.md) | Guidance for AI coding agents working in the repository. |
| [`SECURITY.md`](SECURITY.md) | How to report a vulnerability. |

## Limits and responsible use

- **Answers are only as good as the transcripts.** Automatic captions and speech-to-text mishear names, numbers and amounts. With a language model on, an answer can also misstate what an excerpt says. Open the citation and check it. This is not the official record of any meeting.
- **Coverage is partial and uneven.** Only places and videos you have ingested can answer. On the free path a question about something nobody said can still bring back excerpts that share a common word with it, so open the citations.
- **Public meetings include private people.** Residents speak in public comment, and their words become searchable. If you run an instance, decide how you will handle a request to remove something. With OpenAI turned on, questions and the retrieved excerpts are sent to OpenAI.
- **YouTube's terms and blocking.** The pipeline downloads captions and audio from YouTube. It is meant for public government meeting recordings. YouTube may refuse requests from your network, especially from cloud servers. You are responsible for following the terms of the sources you ingest from and the laws that apply to you.

## Credits and license

The list of places comes from the public dataset [`grammakov/USA-cities-and-states`](https://github.com/grammakov/USA-cities-and-states) (CC0), plus a hand-kept list of Massachusetts cities and towns. The channel lists are public YouTube channels of the places named.

[MIT](LICENSE) © 2026 martechmatthew.
