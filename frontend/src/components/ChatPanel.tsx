"use client";

import { FormEvent, MouseEvent, useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import { CitationCard } from "@/components/CitationCard";
import { citationAnchorId, createCitationLinkPlugin } from "@/lib/citationLinkPlugin";
import type { ChatMessage, UsageInfo } from "@/lib/api";

const CITATION_HREF_PATTERN = /^#citation-(.+)-\d+$/;

interface ChatPanelProps {
  messages: ChatMessage[];
  isLoading: boolean;
  isStreaming?: boolean;
  error: string | null;
  onSend: (message: string) => void;
  usage?: UsageInfo | null;
  limitReached?: boolean;
  requestSent?: boolean;
  onRequestAccess?: () => void;
}

const SUGGESTIONS = [
  "Which cities discussed tree planting, arborists, or urban forestry programs?",
  "What are towns saying about affordable housing and zoning?",
  "Where have residents raised concerns about traffic safety?",
];

function SendSpinner({ className = "text-white" }: { className?: string }) {
  return (
    <svg
      className={`h-5 w-5 animate-spin ${className}`}
      xmlns="http://www.w3.org/2000/svg"
      fill="none"
      viewBox="0 0 24 24"
      aria-hidden="true"
    >
      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
      <path
        className="opacity-75"
        fill="currentColor"
        d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"
      />
    </svg>
  );
}

export function ChatPanel({
  messages,
  isLoading,
  isStreaming,
  error,
  onSend,
  usage,
  limitReached,
  requestSent,
  onRequestAccess,
}: ChatPanelProps) {
  const [input, setInput] = useState("");
  const [expandedSources, setExpandedSources] = useState<Record<string, boolean>>({});
  const [pendingScrollTarget, setPendingScrollTarget] = useState<string | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  const toggleSources = (messageId: string) => {
    setExpandedSources((prev) => ({ ...prev, [messageId]: !prev[messageId] }));
  };

  const expandSources = (messageId: string) => {
    setExpandedSources((prev) => (prev[messageId] ? prev : { ...prev, [messageId]: true }));
  };

  const handleCitationLinkClick = (event: MouseEvent<HTMLAnchorElement>, href: string) => {
    const match = CITATION_HREF_PATTERN.exec(href);
    if (!match) return;
    event.preventDefault();
    expandSources(match[1]);
    setPendingScrollTarget(href.slice(1));
  };

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, isLoading]);

  // Deferred scroll: the target card may not exist in the DOM yet if its
  // message's Sources accordion was just expanded in this same click — this
  // effect re-runs once that expansion (or any other relevant re-render)
  // actually commits, so `getElementById` can find it.
  useEffect(() => {
    if (!pendingScrollTarget) return;
    const el = document.getElementById(pendingScrollTarget);
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "center" });
      setPendingScrollTarget(null);
    }
  }, [pendingScrollTarget, expandedSources]);

  const submit = (text: string) => {
    const trimmed = text.trim();
    if (!trimmed || isLoading) return;
    setInput("");
    onSend(trimmed);
  };

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    submit(input);
  };

  const lastMessage = messages[messages.length - 1];
  const hasUserMessage = messages.some((m) => m.role === "user");
  const showZeroState = !hasUserMessage;
  const awaitingFirstToken =
    isStreaming && hasUserMessage && lastMessage?.role === "assistant" && !lastMessage.content;

  return (
    <div className="flex h-full flex-1 flex-col bg-slate-50">
      <div className="flex-1 overflow-y-auto p-6">
        {showZeroState ? (
          <div className="mx-auto mt-10 max-w-2xl text-center text-slate-600">
            <h2 className="text-2xl font-semibold text-slate-900">
              Ask about local government meetings
            </h2>
            <p className="mt-2 text-sm text-slate-500">
              Search across transcribed city council and committee meetings. Answers cite
              the city and link straight to the moment in the video.
            </p>
            <div className="mt-6 space-y-2">
              {SUGGESTIONS.map((s) => (
                <button
                  key={s}
                  onClick={() => submit(s)}
                  className="block w-full rounded-lg border border-slate-200 bg-white px-4 py-3 text-left text-sm text-slate-700 shadow-sm transition hover:border-slate-300 hover:bg-slate-50"
                >
                  {s}
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className="mx-auto max-w-3xl space-y-4">
            {messages.map((message) => (
              <div
                key={message.id}
                className={`rounded-lg p-4 ${
                  message.role === "user"
                    ? "ml-12 bg-brand-navy text-white shadow-sm"
                    : "mr-12 bg-white shadow-sm"
                }`}
              >
                <div
                  className={`mb-1 text-xs font-medium uppercase tracking-wide ${
                    message.role === "user" ? "text-slate-300" : "text-slate-500"
                  }`}
                >
                  {message.role === "user" ? "You" : "Civic Assistant"}
                </div>
                {message.role === "assistant" ? (
                  <div className="prose prose-sm max-w-none text-slate-800 prose-headings:text-slate-900 prose-strong:text-slate-900 prose-a:text-blue-700">
                    {message.content ? (
                      <ReactMarkdown
                        remarkPlugins={[
                          createCitationLinkPlugin(message.id, message.citations?.length ?? 0),
                        ]}
                        components={{
                          a: ({ href, ...props }) => (
                            <a
                              href={href}
                              {...props}
                              onClick={(event) => href && handleCitationLinkClick(event, href)}
                            />
                          ),
                        }}
                      >
                        {message.content}
                      </ReactMarkdown>
                    ) : null}
                    {isStreaming && message.id === "streaming-assistant" && message.content ? (
                      <span className="ml-0.5 inline-block h-4 w-2 animate-pulse bg-slate-400 align-middle" />
                    ) : null}
                  </div>
                ) : (
                  <p className="whitespace-pre-wrap">{message.content}</p>
                )}
                {message.role === "assistant" && message.citations?.length ? (
                  <div className="mt-4">
                    <button
                      type="button"
                      onClick={() => toggleSources(message.id)}
                      aria-expanded={!!expandedSources[message.id]}
                      className="flex items-center gap-1 text-xs font-medium uppercase tracking-wide text-slate-500 hover:text-slate-700"
                    >
                      <span
                        className={`inline-block transition-transform ${
                          expandedSources[message.id] ? "rotate-90" : ""
                        }`}
                      >
                        ▶
                      </span>
                      Sources ({message.citations.length})
                    </button>
                    {expandedSources[message.id] ? (
                      <div className="mt-2 space-y-2">
                        {message.citations.map((citation, idx) => (
                          <CitationCard
                            key={`${message.id}-${idx}`}
                            id={citationAnchorId(message.id, idx + 1)}
                            citation={citation}
                          />
                        ))}
                      </div>
                    ) : null}
                  </div>
                ) : null}
              </div>
            ))}
            {awaitingFirstToken ? (
              <div className="mr-12 flex items-center gap-2 rounded-lg bg-white p-4 text-sm text-slate-500 shadow-sm">
                <SendSpinner className="text-slate-400" />
                <span className="text-slate-600">Searching transcripts…</span>
              </div>
            ) : null}
            {error ? (
              <div className="mr-12 rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-800 shadow-sm">
                {error}
              </div>
            ) : null}
            <div ref={bottomRef} />
          </div>
        )}
      </div>
      {limitReached ? (
        <div className="border-t border-slate-200 bg-white p-4">
          <div className="mx-auto max-w-3xl rounded-lg border border-slate-200 bg-slate-50 p-4 text-center">
            {requestSent ? (
              <p className="text-sm text-slate-700">
                Thanks — your request has been sent. We&apos;ll be in touch.
              </p>
            ) : (
              <>
                <p className="text-sm text-slate-700">
                  You&apos;ve used all of your free queries for this preview.
                </p>
                <button
                  onClick={onRequestAccess}
                  className="mt-3 rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800"
                >
                  Request Access
                </button>
              </>
            )}
          </div>
        </div>
      ) : (
        <form onSubmit={handleSubmit} className="border-t border-slate-200 bg-white p-4">
          {usage && usage.queriesRemaining >= 0 ? (
            <div className="mx-auto mb-2 max-w-3xl text-right text-xs text-slate-400">
              {usage.queriesUsed}/{usage.queriesUsed + usage.queriesRemaining} queries used
            </div>
          ) : null}
          <div className="mx-auto flex max-w-3xl gap-2">
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Ask about topics in city council meetings…"
              className="flex-1 rounded-lg border border-slate-300 bg-white px-4 py-3 text-sm text-slate-900 placeholder:text-slate-500 outline-none focus:border-slate-500"
              disabled={isLoading}
            />
            <button
              type="submit"
              disabled={isLoading || !input.trim()}
              aria-busy={isLoading}
              aria-label={isLoading ? "Sending message" : "Send message"}
              className="flex h-[46px] min-w-[46px] items-center justify-center rounded-lg bg-brand-blue px-4 py-3 text-sm font-medium text-white hover:bg-brand-blue-dark disabled:opacity-50"
            >
              {isLoading ? <SendSpinner /> : "Send"}
            </button>
          </div>
        </form>
      )}
    </div>
  );
}
