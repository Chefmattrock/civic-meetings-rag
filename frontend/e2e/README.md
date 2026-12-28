# E2E specs

Playwright, Chromium only. Run with `npm run test:e2e` from
`frontend/`. `playwright.config.ts` starts `next dev -p 3001` itself
(`reuseExistingServer` locally) with `NEXT_PUBLIC_API_BASE_URL` pinned to
`http://localhost:8000`, so the backend does not need to be running — every
spec stubs `**/api/chat/stream`, `**/api/chats*`, and
`**/api/chats/*/messages` via `fixtures.ts`'s `stubBackend()`.

## Audit (2026-09-14)

No pre-existing Playwright (or other E2E) specs existed anywhere in the repo
before this suite — nothing to deprecate or migrate. This is the first E2E
suite added to the project.

## Files

- `fixtures.ts` — shared backend stub (`stubBackend()`).
- `homepage.spec.ts` — section order/no-horizontal-scroll at 1440px and
  400px, verbatim homepage copy.
- `navigation.spec.ts` — all four nav links, Get Started, and the chat
  sidebar wordmark.
- `stub-pages.spec.ts` — marker strings on Features / How it Works /
  Cities / About.
- `chat-handoff.spec.ts` — the auto-submit contract: exactly one stream
  request per handoff, final URL, no duplicate request on reload, empty
  submit is a no-op, bare `/chat` shows the zero state. Deliberately does
  not assert on a visible `/chat?q=` URL, since `router.replace("/chat")`
  clears it immediately after dispatch.
