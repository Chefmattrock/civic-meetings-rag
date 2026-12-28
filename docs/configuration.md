# Configuration

Everything the backend and the workers read comes from one class, `Settings` in `backend/app/config.py`. A value is taken from, in order: the process environment, then a `.env` file at the repository root. Copy `.env.example` to `.env` and change only what you need; every setting has a default that works without an account.

Names are case-insensitive, and the table gives them in the usual upper case. Booleans are `true` or `false`.

Never put a real key, address or hostname in a file that is committed. `.env` is git-ignored; the example files hold placeholders only.

## Where the data comes from

| Setting | Default | What it does | Free path |
|---|---|---|---|
| `TARGET_STATE` | `MA` | Two-letter state code. The importers, `discover_channels`, `transcribe_whisper_cpp` and `coverage_report` work on this state only. Empty means every state. | |
| `USE_AGENT_AI_FOR_VIDEOS` | `false` | List channel videos through Agent.ai instead of `yt-dlp`. | `yt-dlp` |
| `USE_AGENT_AI_FOR_TRANSCRIPTS` | `false` | Fetch captions through Agent.ai first. | `youtube-transcript-api`, then `whisper.cpp` |
| `AGENT_AI_API_KEY` | empty | Needed for `discover_channels`, and for the two flags above. | Import channels from a CSV |
| `AGENT_AI_BASE_URL` | `https://api-lr.agent.ai/v1` | Agent.ai endpoint. | |
| `AGENT_AI_RATE_LIMIT_PER_SEC` | `0.5` | Requests per second the client allows itself. | |
| `AGENT_AI_MAX_RETRIES`, `AGENT_AI_429_MAX_RETRIES` | `3`, `8` | Retry budgets for failures and for rate-limit responses. | |

## Search and answers

| Setting | Default | What it does | Free path |
|---|---|---|---|
| `USE_OPENAI_EMBEDDINGS` | `false` | Store a vector for each chunk and search by meaning as well as by keyword. | Keyword search alone |
| `USE_OPENAI_CHAT` | `false` | Have a model write the answer from the retrieved excerpts. | The excerpts, grouped, with their citations |
| `OPENAI_API_KEY` | empty | Needed when either flag above is on. With a flag on and no key, the system falls back to the free path instead of failing. | |
| `EMBEDDING_MODEL` | `text-embedding-3-small` | The vector column holds 1536 numbers, so a model with a different size needs a migration. | |
| `CHAT_MODEL` | `gpt-4o-mini` | The model that writes answers. | |

If you turn embeddings on after chunks already exist, run `python -m workers.embed_chunks` again; it replaces each video's chunks and adds the vectors.

**With embeddings on, every `embed_chunks` run rebuilds the chunks of every transcribed video, and so pays for embedding the whole corpus again, not just what is new.** Try `--limit 20` or `--percent 5` first: the run logs what it spent and extrapolates the cost for everything. With embeddings off, a rerun costs nothing but time.

## Database and addresses

| Setting | Default | What it does |
|---|---|---|
| `DATABASE_URL` | `postgresql+asyncpg://civic:civic@localhost:5432/civic_meetings` | Matches the root `docker-compose.yml`. Use a real password anywhere the database is reachable from outside your machine. |
| `APP_BASE_URL` | `http://localhost:3001` | The frontend's address, allowed to call the API from a browser (CORS). `localhost` and `127.0.0.1` on ports 3000 and 3001 are always allowed. |

## Speech to text for videos with no captions

| Setting | Default | What it does |
|---|---|---|
| `WHISPER_CLI_PATH` | empty | The `whisper-cli` program from whisper.cpp. Empty means the first `whisper-cli` on `PATH`. |
| `WHISPER_MODEL_PATH` | empty | A ggml model file. Empty means `data/models/ggml-base.en.bin` under the repository. A relative path is relative to where you run the worker. |

`transcribe_whisper_cpp` checks both before it starts and, if one is missing, says what to do. The optional tools are listed below.

## Who may use the API

These are described fully in [operating safely](operating-safely.md). Each default is the safe choice.

| Setting | Default | What it does |
|---|---|---|
| `ADMIN_API_TOKEN` | empty | Empty means the admin routes do not exist (404). A value turns them on and must be at least 32 characters, or the API and every worker refuse to start. Generate one with `openssl rand -hex 32`. |
| `ENABLE_API_DOCS` | `false` | Serves `/docs`, `/redoc` and `/openapi.json`. Leave off on a server that is reachable from the internet. |
| `CF_ACCESS_TEAM_DOMAIN`, `CF_ACCESS_AUD` | empty | Set both to require a verified Cloudflare Access login on every request. Setting only one makes every request fail with 401. |
| `QUERY_LIMIT` | `10` | Questions allowed per identity. This is a courtesy limit on one browser, not a cap on spending. |
| `QUERY_LIMIT_BYPASS_EMAILS` | empty | Comma-separated emails exempt from the limit. Honored only for a verified Cloudflare Access login. |

## The "request access" email

The interface has a "request access" form that emails the operator. It is off unless **both** `RESEND_API_KEY` and `OWNER_NOTIFICATION_EMAIL` are set; with either empty, the route accepts the request, sends nothing and stores nothing.

| Setting | Default | What it does |
|---|---|---|
| `RESEND_API_KEY` | empty | A [Resend](https://resend.com) API key. |
| `OWNER_NOTIFICATION_EMAIL` | empty | Where the notice goes. |
| `RESEND_FROM_EMAIL` | `onboarding@resend.dev` | Resend's sandbox sender, which can only deliver to the address the Resend account was created with. Verify your own domain in Resend and use an address on it. |
| `REQUEST_ACCESS_DAILY_CAP` | `20` | Most emails per UTC day across all visitors; each visitor can send one per day. `0` turns the emails off. |

## The frontend

Set these in `frontend/.env.local`, or in your host's environment settings.

| Variable | Default | What it does |
|---|---|---|
| `BACKEND_URL` | `http://127.0.0.1:8000` | Where the Next.js server forwards `/api/*`. Used on the server, so it can be a private address. |
| `NEXT_PUBLIC_API_BASE_URL` | empty | Empty makes the browser call its own origin, which the proxy forwards. Set a full URL only to make the browser call the backend directly; the backend must then allow that origin through `APP_BASE_URL`. |

With neither set, `npm run dev` on port 3001 works against a backend on port 8000.

## The deployment compose file

`deploy/docker-compose.yml` reads `deploy/.env`. In addition to the settings above it uses `POSTGRES_PASSWORD` (the same password must appear inside `DATABASE_URL`, because the env file does not expand variables) and, if you use a Cloudflare Tunnel, `CLOUDFLARE_TUNNEL_TOKEN`. See [`deploy/SELF_HOSTING.md`](../deploy/SELF_HOSTING.md).

## Optional tools

Only the pipeline's later steps need these. The API, the importers and keyword search do not.

**`yt-dlp`** lists channel videos and downloads audio. It is declared as an optional extra, so installing the backend with `pip install -e ".[ingest]"` puts it in the virtualenv's `bin/`, on `PATH` while the virtualenv is active. YouTube changes often; if listing or downloading starts failing, upgrade it first (`pip install -U yt-dlp`).

**`ffmpeg`** converts downloaded audio. Install it from your system's package manager (`sudo apt update && sudo apt install -y ffmpeg`, or `brew install ffmpeg`).

**`whisper.cpp`** transcribes audio when a video has no captions. On macOS: `brew install whisper-cpp`, which provides `whisper-cli`. On Linux, build it:

```bash
sudo apt update && sudo apt install -y build-essential cmake git   # or your distribution's equivalent
git clone https://github.com/ggml-org/whisper.cpp
cd whisper.cpp
cmake -B build && cmake --build build -j --config Release
# the program is build/bin/whisper-cli; put it on PATH, or set WHISPER_CLI_PATH to it
```

If the build stops with errors such as "inlining failed ... target specific option mismatch" (seen on an ARM Linux machine with an older GCC), configure without native CPU tuning and build again: `rm -rf build && cmake -B build -DGGML_NATIVE=OFF && cmake --build build -j --config Release`. The result is a little slower to run and otherwise identical.

**A whisper model.** `ggml-base.en.bin` (about 140 MB, English only) is a good first choice: it is quick even on a CPU. Larger models (`ggml-small.en.bin`, `ggml-large-v3-turbo.bin`) are more accurate and slower. From the repository root:

```bash
mkdir -p data/models
curl -L -o data/models/ggml-base.en.bin \
  https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.en.bin
```

To use a different model, download it the same way and set `WHISPER_MODEL_PATH` to the file.

**`tiktoken`'s vocabulary.** `embed_chunks` counts tokens with `tiktoken`, which downloads its small vocabulary file the first time it runs. The machine needs internet access for that first run.
