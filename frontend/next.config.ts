import type { NextConfig } from "next";

// Where the FastAPI backend listens, as seen by the Next.js server (not the browser).
const backendUrl = process.env.BACKEND_URL ?? "http://127.0.0.1:8000";

// Only the API routes the UI calls (see src/lib/api.ts) are forwarded to the backend. The
// admin API is deliberately not on this list: it must be reached on the backend itself, never
// through the public frontend. A new route the UI needs has to be added here on purpose.
const proxiedApiRoutes = [
  "/api/chat",
  "/api/chat/stream",
  "/api/chats/:path*", // also matches /api/chats itself
  "/api/request-access",
];

const nextConfig: NextConfig = {
  async rewrites() {
    return proxiedApiRoutes.map((source) => ({
      source,
      destination: `${backendUrl}${source}`,
    }));
  },
};

export default nextConfig;
