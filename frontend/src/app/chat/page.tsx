"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { ChatPanel } from "@/components/ChatPanel";
import { ChatSidebar } from "@/components/ChatSidebar";
import { SiteHeader } from "@/components/marketing/SiteHeader";
import {
  deleteChat,
  getChatMessages,
  listChats,
  requestAccess,
  streamMessage,
  updateChatTitle,
  type Citation,
  type ChatMessage,
  type UsageInfo,
} from "@/lib/api";

function ChatPageInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const queryClient = useQueryClient();
  const [activeChatId, setActiveChatId] = useState<string | null>(null);
  const [optimisticUser, setOptimisticUser] = useState<ChatMessage | null>(null);
  const [streamingContent, setStreamingContent] = useState("");
  const [streamingCitations, setStreamingCitations] = useState<Citation[]>([]);
  const [isStreaming, setIsStreaming] = useState(false);
  const [sendError, setSendError] = useState<string | null>(null);
  const [usage, setUsage] = useState<UsageInfo | null>(null);
  const [limitReached, setLimitReached] = useState(false);
  const [requestSent, setRequestSent] = useState(false);
  const streamChatIdRef = useRef<string | null>(null);
  const autoSubmittedRef = useRef(false);

  const resetChatState = () => {
    setOptimisticUser(null);
    setStreamingContent("");
    setStreamingCitations([]);
    setIsStreaming(false);
    setSendError(null);
    setLimitReached(false);
    setRequestSent(false);
    streamChatIdRef.current = null;
  };

  const requestAccessMutation = useMutation({
    mutationFn: requestAccess,
    onSuccess: () => setRequestSent(true),
    onError: () => setSendError("Could not send the request. Please try again."),
  });

  const chatsQuery = useQuery({
    queryKey: ["chats"],
    queryFn: listChats,
  });

  const messagesQuery = useQuery({
    queryKey: ["messages", activeChatId],
    queryFn: () => getChatMessages(activeChatId!),
    enabled: !!activeChatId,
  });

  const renameMutation = useMutation({
    mutationFn: ({ chatId, title }: { chatId: string; title: string }) =>
      updateChatTitle(chatId, title),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["chats"] }),
  });

  const deleteMutation = useMutation({
    mutationFn: deleteChat,
    onSuccess: (_, chatId) => {
      queryClient.invalidateQueries({ queryKey: ["chats"] });
      queryClient.removeQueries({ queryKey: ["messages", chatId] });
      if (activeChatId === chatId) {
        setActiveChatId(null);
        resetChatState();
      }
    },
  });

  const handleNewChat = () => {
    setActiveChatId(null);
    resetChatState();
  };

  const handleSend = async (message: string) => {
    if (isStreaming) return;
    setSendError(null);
    setOptimisticUser({
      id: `temp-user-${Date.now()}`,
      role: "user",
      content: message,
      citations: null,
      created_at: new Date().toISOString(),
    });
    setStreamingContent("");
    setStreamingCitations([]);
    setIsStreaming(true);
    streamChatIdRef.current = activeChatId;

    await streamMessage(message, activeChatId ?? undefined, {
      onMeta: (chatId, citations, meta) => {
        streamChatIdRef.current = chatId;
        setActiveChatId(chatId);
        setStreamingCitations(citations);
        setUsage(meta);
      },
      onToken: (text) => setStreamingContent((prev) => prev + text),
      onDone: async (chatId) => {
        const id = chatId || streamChatIdRef.current;
        await queryClient.invalidateQueries({ queryKey: ["chats"] });
        if (id) await queryClient.refetchQueries({ queryKey: ["messages", id] });
        setIsStreaming(false);
        setOptimisticUser(null);
        setStreamingContent("");
        setStreamingCitations([]);
      },
      onError: (msg) => {
        setSendError(msg || "Something went wrong. Please try again.");
        setIsStreaming(false);
        setStreamingContent("");
      },
      onLimitReached: (info) => {
        setLimitReached(true);
        setUsage({ queriesUsed: info.queriesUsed, queriesRemaining: 0 });
        setIsStreaming(false);
        setOptimisticUser(null);
        setStreamingContent("");
        setStreamingCitations([]);
      },
    });
  };

  // Auto-submit contract (plan "Auto-submit contract"): a `q` param arriving
  // from the marketing homepage's hero form / example chips is sent exactly
  // once. The ref guard is set synchronously before dispatch so React
  // strict-mode double effects can't fire twice, and the URL is cleaned up
  // immediately after dispatch (not after the response) so a refresh or
  // back-navigation never resubmits.
  //
  // Accepted tradeoff (code review pass 1, security lens): /chat?q= is a
  // public deep link, so anyone can send someone else a URL that
  // auto-submits an arbitrary question. This is intentional (plan "Who /
  // Use cases": "First-time visitor from a shared link"), and low-stakes
  // because chat identity is an anonymous per-browser UUID with no real
  // auth (see CLAUDE.md) — visiting such a link only ever consumes the
  // *visitor's own* anonymous query quota, the same as if they'd typed the
  // question themselves. There is no cross-user state change or privilege
  // escalation to gate against.
  useEffect(() => {
    if (autoSubmittedRef.current) return;
    const q = searchParams.get("q");
    autoSubmittedRef.current = true;

    const trimmed = q?.trim();
    if (trimmed) {
      void handleSend(trimmed);
    }
    if (q !== null) {
      router.replace("/chat");
    }
    // Runs once on mount to inspect the initial URL only; handleSend is
    // intentionally excluded to avoid re-running on every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const serverMessages = messagesQuery.data ?? [];
  const displayedMessages: ChatMessage[] = [...serverMessages];
  if (optimisticUser) displayedMessages.push(optimisticUser);
  if (isStreaming && optimisticUser) {
    displayedMessages.push({
      id: "streaming-assistant",
      role: "assistant",
      content: streamingContent,
      citations: streamingCitations.length ? streamingCitations : null,
      created_at: new Date().toISOString(),
    });
  }

  return (
    <div className="flex h-screen flex-col">
      <SiteHeader />
      <div className="flex min-h-0 flex-1">
        <ChatSidebar
          chats={chatsQuery.data ?? []}
          activeChatId={activeChatId}
          onSelectChat={(id) => {
            setActiveChatId(id);
            resetChatState();
          }}
          onNewChat={handleNewChat}
          onRenameChat={(chatId, title) => renameMutation.mutate({ chatId, title })}
          onDeleteChat={(chatId) => deleteMutation.mutate(chatId)}
        />
        <ChatPanel
          messages={displayedMessages}
          isLoading={isStreaming}
          isStreaming={isStreaming}
          error={sendError}
          onSend={handleSend}
          usage={usage}
          limitReached={limitReached}
          requestSent={requestSent}
          onRequestAccess={() => requestAccessMutation.mutate()}
        />
      </div>
    </div>
  );
}

export default function ChatPage() {
  return (
    <Suspense fallback={null}>
      <ChatPageInner />
    </Suspense>
  );
}
