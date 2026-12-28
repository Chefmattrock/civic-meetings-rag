# Operating safely

Read this before you put an instance on the internet. It says what the API exposes, what each protection does, and, just as important, what it does not do.

## The short version

1. **Set a hard spending limit with your LLM provider** if you turn on `USE_OPENAI_CHAT` or `USE_OPENAI_EMBEDDINGS`. `QUERY_LIMIT` is not a spend control (see below), and every `embed_chunks` run with embeddings on re-embeds the whole corpus (see [configuration](configuration.md)).
2. **Leave the admin API off** unless you need it. Off is the default.
3. **Keep Postgres off the public network**, and give it a real password.
4. **Put a login wall in front of the instance** (Cloudflare Access or similar) if you want to decide who can use it.
5. **Run `alembic upgrade head` on every upgrade**, then restart the API.

## What an anonymous visitor can do

On a default install, with no login, a visitor can read and write only their own conversations and send one access request a day. The complete list of write routes reachable without credentials is:

| Route | What it does |
|---|---|
| `POST /api/chat`, `POST /api/chat/stream` | Ask a question (creating the visitor's own chat if needed). Counted against `QUERY_LIMIT`. |
| `POST /api/chats` | Create a chat. The title is limited to 255 characters. |
| `PATCH /api/chats/{id}`, `DELETE /api/chats/{id}` | Rename or delete a chat the visitor owns. |
| `POST /api/request-access` | File an access request (see below). |

Everything is scoped to the visitor's own ID. Nothing reachable without credentials changes places, channels, videos or transcripts, or touches another visitor's chats. `backend/tests/test_api_auth.py` holds this list and fails if a new unauthenticated write route appears without someone adding it on purpose. If you extend the API, either guard the new route or add it to that list deliberately.

The interactive docs (`/docs`, `/redoc`) and the OpenAPI schema (`/openapi.json`) do not exist unless you set `ENABLE_API_DOCS=true`.

## `QUERY_LIMIT` is not a spend cap

Each browser makes up a random ID and keeps it in `localStorage`. `QUERY_LIMIT` (default 10) counts questions per ID. A visitor who clears their browser data, opens a private window or scripts the API gets a fresh ID and a fresh count. So the limit is a courtesy that keeps one ordinary browser from running up your bill by accident. It does not stop a determined person.

If paid APIs are on, the only real cap is the one your provider enforces:

- set a monthly budget or hard usage limit on the OpenAI project that owns the key, and
- use a key that belongs to that project alone, so it can be revoked without touching anything else.

The free path (keyword search, extractive answers) has no per-question cost. Per-IP rate limiting is not built in; if you need it, apply it at your reverse proxy or CDN.

## Controlling who can use it

By default the instance is open to anyone who can reach it. To restrict it, put a login in front of it. The code supports one way directly:

**Cloudflare Access.** Set both `CF_ACCESS_TEAM_DOMAIN` (the part before `.cloudflareaccess.com` in your Zero Trust URL) and `CF_ACCESS_AUD` (the Application Audience tag). The API then requires a verified Access token on every request and identifies the visitor by the email inside it. Setting only one of the two makes every request fail with 401, on purpose. Only an email proven this way can use `QUERY_LIMIT_BYPASS_EMAILS`; a header value that looks like an email gets nothing.

One trap: Cloudflare adds the token only for hostnames covered by an Access application. When the frontend forwards `/api/*` to the backend from its own server (the default), the browser never visits the backend's hostname, so protecting only the backend hostname does not gate your visitors. Protect the hostname people actually open, and make sure the token reaches the backend.

You can use any other login layer instead (a reverse proxy with basic auth, a VPN, a private network). The application does not know about it, so anonymous IDs and `QUERY_LIMIT` still apply inside it.

## The admin API

The admin routes review channels found by automatic discovery (`GET /api/admin/channels`, `PATCH /api/admin/channels/{id}` to mark a channel `verified` or `rejected`). They are off by default: with `ADMIN_API_TOKEN` empty they are not mounted and return 404.

To use them:

```bash
openssl rand -hex 32          # generate a token; put it in .env as ADMIN_API_TOKEN
```

A token shorter than 32 characters is refused at startup: the API, the workers and Alembic all stop, with an error that names the setting and never prints the value. Send the token as the `X-Admin-Token` header, and call the **backend** directly. The frontend never forwards `/api/admin/*`, so the public site cannot reach it. Treat the token like a password: keep it out of version control, rotate it by changing the value and restarting, and unset it when you are done.

## The "request access" email

The `POST /api/request-access` route emails you when a visitor asks for access. It is off unless both `RESEND_API_KEY` and `OWNER_NOTIFICATION_EMAIL` are set. When on, it cannot be used to flood you: one email per visitor per UTC day, and at most `REQUEST_ACCESS_DAILY_CAP` (default 20) across everyone, claimed in the database before anything is sent. It always answers 204, so it does not reveal whether a message was sent or the cap was hit. Resend's sandbox sender (`onboarding@resend.dev`) can only deliver to the address your Resend account was created with; verify your own domain to send from it.

## Database and secrets

- Postgres should be reachable only by the API and by you. In the deployment compose file it has no published port. If you must reach it from the host to run the workers, publish it on loopback only (`127.0.0.1:5432:5432`), never on all interfaces.
- Change the default `civic` password anywhere the database is not purely local.
- `.env`, `deploy/.env` and `frontend/.env.local` are git-ignored. Do not commit them, paste them into an issue or bake them into an image.
- Back up the database (`pg_dump -Fc`). Transcripts take time to produce; chats are the only data your users create.
- If a secret is ever committed, rotate it. Removing it from the latest commit does not remove it from history.

## What you ingest

The pipeline downloads audio and captions from YouTube for transcription. It is meant for public government meeting recordings. You are responsible for following the terms of the sources you ingest from and the laws that apply to you.

## Upgrading

```bash
git pull
cd backend && source .venv/bin/activate
python -m pip install -e ".[ingest]"
alembic upgrade head          # every upgrade; it does nothing if you are already current
```

Then rebuild and restart the API image (see [`deploy/SELF_HOSTING.md`](../deploy/SELF_HOSTING.md)) and rebuild the frontend.

## Reporting a problem

See [`SECURITY.md`](../SECURITY.md).
