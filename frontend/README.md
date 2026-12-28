# Civic Meetings frontend

The web app for Civic Meetings: a chat screen that answers questions about local-government meetings, with each answer linked to the moment in the video. It is a [Next.js](https://nextjs.org) 15 App Router app styled with Tailwind. The backend it talks to is described in the [root README](../README.md).

## Run it

```bash
npm install
npm run dev        # http://localhost:3001
```

The dev server listens on port **3001**. It forwards `/api/*` to the backend at `http://127.0.0.1:8000` (start the backend first; see the root README), so nothing needs configuring for a local setup.

## Configuration

| Variable | Default | What it does |
|---|---|---|
| `BACKEND_URL` | `http://127.0.0.1:8000` | Where this app's server forwards `/api/*`. It is read when the app is **built**, so set it before `npm run build` and rebuild after changing it. |
| `NEXT_PUBLIC_API_BASE_URL` | empty | Empty makes the browser call its own origin, which forwards to `BACKEND_URL`. Set a full URL (see `.env.local.example`) to make the browser call the backend directly; the backend must then allow that origin (`APP_BASE_URL`). |

Put local values in `.env.local`, which git ignores. [`docs/configuration.md`](../docs/configuration.md) covers the rest of the setup.

The forwarding is an allowlist in `next.config.ts`. It sends only the routes the interface calls, and never `/api/admin/*`, so the admin API cannot be reached through this app. A new route the interface needs has to be added to that list.

## Scripts

```bash
npm run lint        # ESLint
npm run build       # production build
npm start           # serve the build (pass -p 3001 to use the same port as dev)
npm run test:e2e    # Playwright tests (Chromium); they stub the backend and start their own dev server on 3001
```

The first time you run the Playwright tests, install the browser: `npx playwright install chromium`.

## Layout

- `src/app/chat/`: the chat screen.
- `src/app/(marketing)/`: the Features, How it Works, Cities and About pages.
- `src/lib/api.ts`: backend calls, including the streamed answer.
- `src/lib/user.ts`: the anonymous per-browser ID, kept in `localStorage`.
- `e2e/`: the Playwright specs.

This repository pins a recent Next.js 15 release (see `package.json`). Check the [official docs](https://nextjs.org/docs) for that version before assuming a convention, and watch for deprecation notices in the build output.
