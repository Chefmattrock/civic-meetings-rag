# Self-hosting

How to run Civic Meetings on a small Linux server. It assumes you can use a shell and Docker; it does not assume any particular cloud. Every hostname, address and secret below is a placeholder (`example.com` names are reserved and never resolve to anyone's real server): substitute your own.

Read [operating safely](../docs/operating-safely.md) before you expose an instance to the internet. In particular, set a hard spending limit with your LLM provider if you turn on a paid API.

## What you will run

```
   browser ──► frontend (Next.js, port 3001) ──► API (FastAPI image, port 8000) ──► Postgres + pgvector
                    │  forwards /api/* server-side          ▲
                    └───────────────────────────────────────┘

   ingestion workers (a virtualenv, run by you) ───────────────────────────────────► Postgres
```

Four parts, each with a different home:

| Part | Runs as | Where |
|---|---|---|
| Postgres with pgvector | a container | the server |
| The API | a container built from `backend/Dockerfile` (runs as an unprivileged user) | the server |
| The frontend | `npm run build` then `npm start`, or a Next.js host such as Vercel | the server, or elsewhere |
| The ingestion workers and import scripts | a Python virtualenv | any machine that can reach Postgres |

The Docker image serves the API **only**. The workers (fetch videos, fetch transcripts, transcribe, index) need tools such as `yt-dlp`, `ffmpeg` and `whisper.cpp`, so they run from a virtualenv, not from the image. Section 5 covers the two ways to get data into the database.

## 1. What you need

- A Linux server with Docker and the Compose plugin (`docker compose version` should work). A small server runs the API and Postgres comfortably; transcription is the heavy part (section 5).
- This repository on the server (`git clone <this repository>`).
- A way for visitors to reach the frontend, and, if the frontend runs elsewhere, a way for it to reach the API: a Cloudflare Tunnel, or a reverse proxy you already use. Both are described below.

## 2. Configure

From the repository root:

```bash
cd deploy
cp .env.example .env
chmod 600 .env
```

Edit `.env`. The minimum is:

- `POSTGRES_PASSWORD`: a long random password, and `DATABASE_URL`: the same password inside it. The file does not expand variables, so the password has to be written out in both places. This puts one new random password in both:

  ```bash
  sed -i.bak "s/changeme-generate-a-real-password/$(openssl rand -hex 24)/g" .env && rm .env.bak
  ```
- `APP_BASE_URL`: the address people will open in their browser.

Everything else has a safe default; the file's comments say what each setting does, and [configuration](../docs/configuration.md) lists them all. If you want the admin API (it is off by default), set `ADMIN_API_TOKEN` to the output of `openssl rand -hex 32`. A value shorter than 32 characters stops the API from starting.

## 3. Start the database and the API

Pick the file that matches how you will reach the API:

- **Cloudflare Tunnel:** `docker-compose.yml`. It adds a `cloudflared` service and publishes no ports. Set `CLOUDFLARE_TUNNEL_TOKEN` in `.env`, and in the Zero Trust dashboard route a public hostname (for example `api.example.com`) to `http://backend:8000`.
- **Your own reverse proxy, or everything on one host:** `docker-compose.proxy.yml`. It has no tunnel and publishes the API on `127.0.0.1:8000` and Postgres on `127.0.0.1:5432`, both loopback only.

```bash
# in deploy/
docker compose -f docker-compose.proxy.yml up -d --build      # or: docker compose up -d --build
docker compose -f docker-compose.proxy.yml ps                  # postgres should become "healthy"
```

Apply the database migrations. Do this after the first start **and after every upgrade**:

```bash
docker compose -f docker-compose.proxy.yml exec backend alembic upgrade head
```

Check that the API answers:

```bash
curl -s http://127.0.0.1:8000/health          # {"status":"ok"}   (proxy file)
```

The API starts with an empty database and answers questions with "I couldn't find relevant meeting transcript data". It needs data (section 5).

## 4. The frontend

The frontend is a separate Next.js app that forwards `/api/*` to the backend from its own server, using `BACKEND_URL`. **`BACKEND_URL` is read when the app is built**, so set it before `npm run build` and rebuild if you change it.

**On the same server** (simplest; the API never needs a public address):

```bash
cd frontend
npm ci
BACKEND_URL=http://127.0.0.1:8000 npm run build
npm start -- -p 3001
```

Run `npm start` under whatever you use to keep a process alive (systemd, a process manager), and put a TLS-terminating reverse proxy in front of port 3001 for your public hostname.

**On a Next.js host such as Vercel:** deploy the `frontend/` directory, and set `BACKEND_URL` to the API's public address (for example `https://api.example.com`) in the host's environment settings. The API must then be reachable from that host, which is what the Cloudflare Tunnel or a reverse proxy is for.

A minimal reverse-proxy rule, here in Caddy syntax, for exposing the API itself:

```
api.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

## 5. Load data

The database starts empty. The steps are in [bring your own data](../docs/bring-your-own-data.md). Run them from a virtualenv on a machine that can reach Postgres. There are two ways to arrange that.

**A. Run the workers on the server.** Use `docker-compose.proxy.yml`, which publishes Postgres on the loopback interface. Set up the virtualenv as in the README, and in the repository-root `.env` (the workers read this file, not `deploy/.env`) point at the loopback port, using the same password:

```
DATABASE_URL=postgresql+asyncpg://civic:YOUR_PASSWORD@127.0.0.1:5432/civic_meetings
```

Then run the import scripts and workers as described in the data guide. Transcription with whisper.cpp is CPU-heavy; on a small server, start with a few videos.

**B. Ingest on another machine and restore a dump.** Run the pipeline on a laptop or a bigger box against its own local Postgres (the root `docker-compose.yml`), then copy the result to the server:

```bash
# on the machine that did the ingestion
pg_dump -Fc -h 127.0.0.1 -U civic civic_meetings > civic.pgc

# copy civic.pgc to the server, then restore it into the running database
docker compose -f docker-compose.proxy.yml exec -T postgres \
  pg_restore -U civic -d civic_meetings --clean --if-exists < civic.pgc
```

Run `alembic upgrade head` afterwards so the restored schema is current. A dump holds everything in the database, chats included, so treat it as private and delete copies you no longer need.

## 6. Check it works

1. `curl -s http://127.0.0.1:8000/health` returns `{"status":"ok"}`.
2. Open your frontend's address and ask a question using a word that occurs in what you ingested. The answer should come back with citation cards that open the video at that moment.
3. From outside the server, confirm Postgres is not reachable (`nc -vz <server address> 5432` should fail) and, if you use the admin API, that `/api/admin/channels` answers 404 without the token header on the **frontend's** address.

## 7. Upgrading

```bash
git pull
cd deploy
docker compose -f docker-compose.proxy.yml up -d --build      # rebuilds the API image
docker compose -f docker-compose.proxy.yml exec backend alembic upgrade head
# then rebuild and restart the frontend (section 4)
```

Always run `alembic upgrade head` after an upgrade: a release can add a table or a column, and the API will fail on a request that needs it until you do. Back up first (below).

## 8. Backups

Take a dump before every upgrade and on a schedule:

```bash
docker compose -f docker-compose.proxy.yml exec -T postgres \
  pg_dump -Fc -U civic civic_meetings > "civic_$(date +%F).pgc"
```

Store dumps somewhere private. Transcripts take hours to produce; chats are the only data your visitors create. To restore, use the `pg_restore` command in section 5B.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| The API container exits at once | A setting failed validation. `docker compose logs backend` names it, without printing the value. The usual one is `ADMIN_API_TOKEN` shorter than 32 characters. |
| Every request returns 401 | Exactly one of `CF_ACCESS_TEAM_DOMAIN` and `CF_ACCESS_AUD` is set, or the Access application does not cover the hostname the request reaches. Set both or neither. |
| A request returns 500 "relation ... does not exist" | The migrations were not applied. Run `alembic upgrade head`. |
| `alembic upgrade head` or a request fails with "password authentication failed for user civic" | `POSTGRES_PASSWORD` and the password inside `DATABASE_URL` differ. Make them the same. If the database was already started with the wrong one, either change the password inside Postgres or, on a fresh install with nothing in it, remove the volume (`docker compose down -v`) and start again. |
| The frontend shows an error on every question | `BACKEND_URL` was wrong when the frontend was built. Fix it and rebuild. |
| Answers say nothing was found | The database has no indexed transcripts yet, or the question's words are not in them. Run `python -m scripts.coverage_report`. |
