# Architecture

Civic Meetings turns the YouTube recordings of local-government meetings into something you can search and ask questions of, with every answer pointing back to the moment in the video. This page explains how the pieces fit and why they are built the way they are. For setup, start with the [README](../README.md).

## The big picture

```
  INGESTION (run by the operator, from a virtualenv, in order, each step safe to re-run)

  data/*.csv ──► import_jurisdictions ──► jurisdictions ─┐
  (places, channels)                                     ├─ linked by import_channels
  channel CSV ──► import_channels ───────► youtube_channels ┘   (or discover_channels, with Agent.ai)
                                                │
                       fetch_videos (yt-dlp) ───┘──► videos            status: pending
                                                        │
              fetch_transcripts (captions) ─────────────┤──► success | no_captions
              transcribe_whisper_cpp (audio → text) ────┘     (whisper.cpp for the no_captions ones)
                                                        │
                                  transcript_segments (timed lines of text)
                                                        │
                       embed_chunks ────────────────────┴──► transcript_chunks
                                                              ├─ tsvector  (always)
                                                              └─ embedding (only if OpenAI is on)

  SERVING (long-running)

  browser ──► Next.js frontend ──/api/*──► FastAPI backend ──► Postgres + pgvector
              (port 3001)         proxy     (port 8000)          │
                                              │                  └─ chunks, chats, messages
                                              ├─ retrieve: vector + keyword, merged
                                              └─ answer: OpenAI chat, or an extractive summary
```

The backend and the ingestion workers share one codebase (`backend/`) and one database. They run separately: the Docker image serves the API only, and the workers run from a virtualenv on any machine that can reach Postgres.

## Ingestion

Ingestion is a chain of small workers. Each one looks at a status column, claims a batch of rows that are not done, does its job and writes the result back. Because progress lives in the database and not in the process, you can stop a worker at any point and run it again; it carries on with what is left. Running a step twice does no harm.

| Step | Command | Reads | Writes | Needs |
|---|---|---|---|---|
| Places | `python -m scripts.import_jurisdictions` | `data/jurisdictions_seed.csv` | `jurisdictions`, `government_bodies` | nothing |
| Channels | `python -m scripts.import_channels` | a channel CSV | `youtube_channels`, `jurisdiction_channels` | nothing |
| Channels, automatic | `python -m workers.discover_channels` | `jurisdictions` | the same | an Agent.ai key |
| Videos | `python -m workers.fetch_videos` | channels | `videos` (`pending`) | `yt-dlp` |
| Captions | `python -m workers.fetch_transcripts` | `pending` videos | `transcript_segments`; `success` or `no_captions` | nothing |
| Speech to text | `python -m workers.transcribe_whisper_cpp` | `no_captions` videos | `transcript_segments`; `success` or `failed` | `yt-dlp`, `ffmpeg`, `whisper.cpp` |
| Index | `python -m workers.embed_chunks` | `success` videos | `transcript_chunks` | nothing (OpenAI adds vectors) |

What each step does that is worth knowing:

- **Videos.** `fetch_videos` asks `yt-dlp` for a channel's newest 100 videos, keeps those published in the last 365 days, and keeps only titles that look like meetings (council, commission, board, committee, hearing, agenda and similar words). It adds them as `pending`. Changing the window or the words means editing `backend/discovery/ytdlp_helper.py` and `backend/discovery/channel_parser.py`.
- **Captions.** `fetch_transcripts` uses the `youtube-transcript-api` package. A video YouTube has no captions for becomes `no_captions`, which is a normal outcome and not an error. Anything else that goes wrong says nothing about the video, so it is never recorded that way: a network failure leaves that video `pending`, and if YouTube is blocking the network (common on cloud hosts) the run stops with a message and every unfetched video stays `pending`. The worker takes `--limit N` so a first run can stop after a few videos.
- **Speech to text.** `transcribe_whisper_cpp` is the fallback for `no_captions` videos. It downloads the audio with `yt-dlp` while `whisper.cpp` transcribes earlier downloads, so the two overlap. A video that fails is marked `failed` and its attempts are counted; `--retry-failed` tries again on those that have not reached `--max-attempts`. `--include-pending` skips the caption step for videos that have not been tried yet, which is how you force this path on a chosen video. `--channel-urls`, `--jurisdiction` and `--max-minutes` narrow a run to a few videos or the first minutes of each.
- **Index.** `embed_chunks` cuts each transcript into windows of 600 tokens with 100 tokens of overlap, each keeping the start time of its first line so a citation can link to that second of the video. Every chunk gets a Postgres `tsvector` for keyword search. A vector embedding is added only when `USE_OPENAI_EMBEDDINGS=true`. Re-running replaces a video's chunks.

The scope of a run follows `TARGET_STATE`. The importers, `discover_channels` and `transcribe_whisper_cpp` all read it; an empty value means every state, and `--all-states` or `--state XX` overrides it on the command line.

### Paid services are opt-in

Every paid or external API sits behind its own flag that defaults to off, and each has a free path, so the whole pipeline runs end to end with no API key at all:

| Capability | Free path (default) | Opt-in |
|---|---|---|
| Find channels | a CSV you write or edit (`import_channels`) | `discover_channels` with Agent.ai |
| List videos | `yt-dlp` | `USE_AGENT_AI_FOR_VIDEOS` |
| Get captions | `youtube-transcript-api` | `USE_AGENT_AI_FOR_TRANSCRIPTS` |
| No captions | local `whisper.cpp` | none |
| Search | Postgres full-text search | `USE_OPENAI_EMBEDDINGS` adds vector search |
| Answers | extractive: the best excerpts, grouped | `USE_OPENAI_CHAT` writes a synthesized answer |

When you add a feature that calls a paid API, follow the same rule: gate it behind a setting that defaults to off and keep a path that works without it. `docs/configuration.md` lists every setting.

## Retrieval and answers

A question goes through `POST /api/chat` or `POST /api/chat/stream` (server-sent events: a `meta` event, then `token` events, then `done`). The code is in `backend/app/rag/` and `backend/app/api/chat.py`.

1. **Retrieve.** `hybrid_retrieve` finds the 20 best chunks. With OpenAI embeddings on, it runs a vector search (cosine similarity in pgvector) and a keyword search (`websearch_to_tsquery` over the `tsvector`), pools both lists and ranks each chunk by its higher score. With embeddings off, or if embedding the question fails (a rate limit, a rejected key, a network error), it runs the keyword search alone. Retrieval never fails because a paid service is unavailable.

   The keyword search first looks for chunks that contain every word of the question (common words such as "what" and "the" are ignored, and words are matched by stem). A question in plain language rarely has all its words in one chunk, so when no chunk matches that strictly, the search relaxes to chunks that contain *any* of the words, best match first. The relaxed search cannot tell a generic word from the topic, so a question about something nobody said can still return excerpts that share a common word such as "board" or "permit"; it finds nothing only when none of the words appears. The citations are there to check what comes back, and the best match is listed first.
2. **Answer.** With `USE_OPENAI_CHAT=true` and a key, the retrieved text is sent to the model, which writes an answer. Otherwise, or if the call fails, the answer is built without a model: the excerpts, grouped by meeting. This is the same shape either way, so the interface does not change.
3. **Cite.** `build_citations` collapses the chunks to one citation per video, anchored to its best-scoring chunk, with a link that opens the video at that time.

The question and the answer, with its citations, are stored. The question is saved before retrieval starts, so a dropped connection does not lose it.

### Who is asking

By default each browser invents a random UUID (`frontend/src/lib/user.ts`) and sends it as `X-Anonymous-User-Id`; any value that is not a UUID is refused with 400. That ID owns the chats it creates, and `QUERY_LIMIT` counts questions per ID.

If you set `CF_ACCESS_TEAM_DOMAIN` or `CF_ACCESS_AUD`, the API switches to Cloudflare Access mode instead: every request must carry a verified Access token, and the identity is the email inside it. Only a verified email can use the `QUERY_LIMIT_BYPASS_EMAILS` exemption. See [operating safely](operating-safely.md) for what each mode does and does not protect.

## Data model

```
jurisdictions ──< jurisdiction_channels >── youtube_channels ──< videos ──< transcript_segments
      │                                                            │
      └──< government_bodies                                       └──< transcript_chunks (text, tsvector, embedding)

chats ──< chat_messages              access_requests (the request-access throttle)
```

A channel can serve several places (a regional board, say), and a place can have several channels, which is why they are joined through `jurisdiction_channels`. Segments are the raw timed captions; chunks are what retrieval searches. They are separate tables so you can change the chunk size and re-index without fetching any transcript again. Chats and messages belong to an identity key (an anonymous UUID, or a verified email in Access mode), not to a place.

Migrations are in `backend/alembic/versions/`. Run `alembic upgrade head` from `backend/` on first setup and on every upgrade.

## The web app

`frontend/` is a Next.js 15 App Router app styled with Tailwind. `src/app/chat/` is the chat screen (a chat list and a conversation, each answer with its citation cards); the other pages are short marketing pages. `src/lib/api.ts` calls the backend, and `next.config.ts` forwards `/api/*` to `BACKEND_URL` (default `http://127.0.0.1:8000`) so the browser only ever talks to one origin.

The proxy is an allowlist. It forwards only the routes the interface uses and never `/api/admin/*`, so the admin API cannot be reached through the public site. A new route the interface needs has to be added to the list in `next.config.ts` on purpose.

## Design choices

- **Progress lives in the database.** Status columns, not in-memory queues, are what makes the workers resumable and safe to run twice. A crash costs at most the item in flight.
- **Every external service has a fallback.** The default install needs no accounts. That is a design goal, not a convenience: it keeps the project runnable and testable by anyone.
- **Secure by default.** Anything that widens what the API exposes (the admin routes, the interactive docs, a login wall) is a setting whose default is the safe choice, and `backend/tests/test_api_auth.py` lists every write route reachable without credentials and fails if that list changes without someone meaning it.
- **Chunks keep their timestamps.** A cited excerpt links to the second it was said, which is what makes an answer checkable.
- **One database.** Postgres with pgvector holds relational data, full-text search and vectors, so there is nothing else to run.
