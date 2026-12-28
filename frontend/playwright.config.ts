import { defineConfig, devices } from "@playwright/test";

// Scoped to Chromium only per plan Risk R5 (browser-download / CI friction).
// The backend is not required for these specs: frontend/src/lib/api.ts calls
// an absolute NEXT_PUBLIC_API_BASE_URL, so specs stub **/api/chat/stream and
// **/api/chats* with page.route() instead of running the real backend.
export default defineConfig({
  testDir: "./e2e",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: "list",
  use: {
    baseURL: "http://localhost:3001",
    trace: "on-first-retry",
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
  webServer: {
    command: "npm run dev",
    url: "http://localhost:3001",
    reuseExistingServer: !process.env.CI,
    env: {
      NEXT_PUBLIC_API_BASE_URL: "http://localhost:8000",
    },
  },
});
