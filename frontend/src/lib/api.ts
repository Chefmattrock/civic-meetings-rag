import { getAnonymousUserId } from "./user";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "";

export interface Chat {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations: Citation[] | null;
  created_at: string;
}

export interface Citation {
  city: string;
  state: string;
  government_body?: string | null;
  summary: string;
  video_title?: string | null;
  channel_url?: string | null;
  video_url?: string | null;
  video_url_ts?: string | null;
  timestamp?: string | null;
  excerpt?: string | null;
}

export interface ChatResponse {
  chat_id: string;
  answer: string;
  citations: Citation[];
  queries_used: number;
  queries_remaining: number;
}

export interface UsageInfo {
  queriesUsed: number;
  queriesRemaining: number;
}

export interface LimitReachedInfo {
  queriesUsed: number;
  limit: number;
}

export class QueryLimitError extends Error {
  constructor(
    public queriesUsed: number,
    public limit: number,
  ) {
    super("Query limit reached");
  }
}

export interface StreamCallbacks {
  onMeta: (chatId: string, citations: Citation[], usage: UsageInfo) => void;
  onToken: (text: string) => void;
  onDone: (chatId: string) => void;
  onError: (message: string) => void;
  onLimitReached: (info: LimitReachedInfo) => void;
}

async function apiFetch<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    "X-Anonymous-User-Id": getAnonymousUserId(),
    ...(options.headers as Record<string, string> | undefined),
  };

  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...options,
      headers,
    });
  } catch {
    throw new Error(
      "Could not reach the API. Make sure the backend is running on port 3000 and restart the frontend dev server after config changes."
    );
  }

  if (!response.ok) {
    if (response.status === 402) {
      const body = await response.json().catch(() => null);
      const detail = body?.detail;
      throw new QueryLimitError(detail?.queries_used ?? 0, detail?.limit ?? 0);
    }
    const text = await response.text();
    throw new Error(text || `Request failed: ${response.status}`);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return response.json() as Promise<T>;
}

export function listChats(): Promise<Chat[]> {
  return apiFetch<Chat[]>("/api/chats");
}

export function createChat(title = "New chat"): Promise<Chat> {
  return apiFetch<Chat>("/api/chats", {
    method: "POST",
    body: JSON.stringify({ title }),
  });
}

export function updateChatTitle(chatId: string, title: string): Promise<Chat> {
  return apiFetch<Chat>(`/api/chats/${chatId}`, {
    method: "PATCH",
    body: JSON.stringify({ title }),
  });
}

export function deleteChat(chatId: string): Promise<void> {
  return apiFetch<void>(`/api/chats/${chatId}`, { method: "DELETE" });
}

export function getChatMessages(chatId: string): Promise<ChatMessage[]> {
  return apiFetch<ChatMessage[]>(`/api/chats/${chatId}/messages`);
}

export function sendMessage(message: string, chatId?: string): Promise<ChatResponse> {
  return apiFetch<ChatResponse>("/api/chat", {
    method: "POST",
    body: JSON.stringify({ message, chat_id: chatId ?? null }),
  });
}

export function requestAccess(): Promise<void> {
  return apiFetch<void>("/api/request-access", { method: "POST" });
}

export async function streamMessage(
  message: string,
  chatId: string | undefined,
  callbacks: StreamCallbacks,
): Promise<void> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}/api/chat/stream`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Anonymous-User-Id": getAnonymousUserId(),
      },
      body: JSON.stringify({ message, chat_id: chatId ?? null }),
    });
  } catch {
    callbacks.onError(
      "Could not reach the API. Make sure the backend is running on port 3000.",
    );
    return;
  }

  if (!response.ok || !response.body) {
    const text = await response.text().catch(() => "");
    callbacks.onError(text || `Request failed: ${response.status}`);
    return;
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  const dispatch = (rawEvent: string) => {
    let eventName = "message";
    const dataLines: string[] = [];
    for (const line of rawEvent.split("\n")) {
      if (line.startsWith("event:")) eventName = line.slice(6).trim();
      else if (line.startsWith("data:")) dataLines.push(line.slice(5).trimStart());
    }
    if (dataLines.length === 0) return;
    let payload: {
      text?: string;
      chat_id?: string;
      citations?: Citation[];
      queries_used?: number;
      queries_remaining?: number;
      limit?: number;
    };
    try {
      payload = JSON.parse(dataLines.join("\n"));
    } catch {
      return;
    }
    if (eventName === "meta") {
      callbacks.onMeta(payload.chat_id ?? "", payload.citations ?? [], {
        queriesUsed: payload.queries_used ?? 0,
        queriesRemaining: payload.queries_remaining ?? 0,
      });
    } else if (eventName === "token") {
      if (payload.text) callbacks.onToken(payload.text);
    } else if (eventName === "done") {
      callbacks.onDone(payload.chat_id ?? "");
    } else if (eventName === "limit_reached") {
      callbacks.onLimitReached({
        queriesUsed: payload.queries_used ?? 0,
        limit: payload.limit ?? 0,
      });
    }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let sep: number;
    while ((sep = buffer.indexOf("\n\n")) !== -1) {
      const rawEvent = buffer.slice(0, sep);
      buffer = buffer.slice(sep + 2);
      if (rawEvent.trim()) dispatch(rawEvent);
    }
  }
  if (buffer.trim()) dispatch(buffer);
}
