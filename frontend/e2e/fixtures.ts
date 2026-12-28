import type { Page } from "@playwright/test";

/**
 * Stubs the two backend endpoints the chat UI calls, so these specs run
 * against `next dev` without the FastAPI backend (plan Stack decisions:
 * origin-agnostic globs because frontend/src/lib/api.ts calls an absolute
 * NEXT_PUBLIC_API_BASE_URL, typically http://localhost:8000 in dev).
 */
export async function stubBackend(page: Page) {
  const streamRequests: Array<{ postData: string | null }> = [];

  await page.route("**/api/chat/stream", async (route) => {
    streamRequests.push({ postData: route.request().postData() });
    await route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body:
        'event: meta\ndata: {"chat_id":"stub-chat-1","citations":[]}\n\n' +
        'event: token\ndata: {"text":"Stubbed answer."}\n\n' +
        'event: done\ndata: {"chat_id":"stub-chat-1"}\n\n',
    });
  });

  // getChatMessages() is refetched right after the stream's "done" event
  // (so history survives a client disconnect); stub it too so the
  // just-streamed exchange stays visible instead of reverting to the zero
  // state once the real backend isn't there to serve it.
  await page.route("**/api/chats/*/messages", (route) => {
    const question = streamRequests[streamRequests.length - 1];
    const message = question ? JSON.parse(question.postData ?? "{}").message : "";
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify([
        {
          id: "stub-user-1",
          role: "user",
          content: message,
          citations: null,
          created_at: new Date().toISOString(),
        },
        {
          id: "stub-assistant-1",
          role: "assistant",
          content: "Stubbed answer.",
          citations: [],
          created_at: new Date().toISOString(),
        },
      ]),
    });
  });

  await page.route("**/api/chats*", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: "[]" })
  );

  return streamRequests;
}
