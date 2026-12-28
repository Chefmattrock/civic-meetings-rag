"use client";

import { useState } from "react";
import type { Chat } from "@/lib/api";

interface ChatSidebarProps {
  chats: Chat[];
  activeChatId: string | null;
  onSelectChat: (chatId: string) => void;
  onNewChat: () => void;
  onRenameChat: (chatId: string, title: string) => void;
  onDeleteChat: (chatId: string) => void;
}

function PencilIcon() {
  return (
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20" fill="currentColor" className="h-4 w-4">
      <path d="m2.695 14.762-1.262 3.154a.5.5 0 0 0 .65.65l3.155-1.262a4 4 0 0 0 1.343-.885L17.5 5.501a2.121 2.121 0 0 0-3-3L3.58 13.419a4 4 0 0 0-.885 1.343Z" />
    </svg>
  );
}

function TrashIcon() {
  return (
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20" fill="currentColor" className="h-4 w-4">
      <path
        fillRule="evenodd"
        d="M8.75 1A2.75 2.75 0 0 0 6 3.75v.443c-.795.077-1.584.176-2.365.298a.75.75 0 1 0 .23 1.482l.149-.022.841 9.24A2.75 2.75 0 0 0 7.596 19h4.807a2.75 2.75 0 0 0 2.742-2.53l.841-9.24.149.023a.75.75 0 0 0 .23-1.482A41.03 41.03 0 0 0 14 4.193V3.75A2.75 2.75 0 0 0 11.25 1h-2.5ZM10 4c.84 0 1.673.025 2.5.075V3.75c0-.69-.56-1.25-1.25-1.25h-2.5c-.69 0-1.25.56-1.25 1.25v.325C8.327 4.025 9.16 4 10 4ZM8.58 8.72a.75.75 0 0 0-1.5.06l.3 7.5a.75.75 0 1 0 1.5-.06l-.3-7.5Zm4.34.06a.75.75 0 1 0-1.5-.06l-.3 7.5a.75.75 0 1 0 1.5.06l.3-7.5Z"
        clipRule="evenodd"
      />
    </svg>
  );
}

export function ChatSidebar({
  chats,
  activeChatId,
  onSelectChat,
  onNewChat,
  onRenameChat,
  onDeleteChat,
}: ChatSidebarProps) {
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editTitle, setEditTitle] = useState("");
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);

  const startEdit = (chat: Chat) => {
    setConfirmDeleteId(null);
    setEditingId(chat.id);
    setEditTitle(chat.title);
  };

  const saveEdit = (chatId: string) => {
    const title = editTitle.trim();
    if (title) {
      onRenameChat(chatId, title);
    }
    setEditingId(null);
  };

  const requestDelete = (chatId: string) => {
    setEditingId(null);
    setConfirmDeleteId(chatId);
  };

  const confirmDelete = (chatId: string) => {
    onDeleteChat(chatId);
    setConfirmDeleteId(null);
  };

  return (
    <aside className="flex h-full w-72 flex-col border-r border-slate-200 bg-white">
      <div className="border-b border-slate-200 p-4">
        <button
          onClick={onNewChat}
          className="w-full rounded-md bg-brand-blue px-3 py-2 text-sm font-medium text-white hover:bg-brand-blue-dark"
        >
          New chat
        </button>
      </div>
      <div className="flex-1 overflow-y-auto p-2">
        {chats.length === 0 ? (
          <p className="px-2 py-4 text-sm text-slate-500">No chats yet</p>
        ) : (
          chats.map((chat) => (
            <div
              key={chat.id}
              className={`group mb-1 rounded-md px-2 py-1 ${
                activeChatId === chat.id ? "bg-slate-100" : "hover:bg-slate-50"
              }`}
            >
              {editingId === chat.id ? (
                <input
                  autoFocus
                  value={editTitle}
                  onChange={(e) => setEditTitle(e.target.value)}
                  onBlur={() => saveEdit(chat.id)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") saveEdit(chat.id);
                    if (e.key === "Escape") setEditingId(null);
                  }}
                  className="w-full rounded border border-slate-300 bg-white px-2 py-1 text-sm text-slate-900"
                />
              ) : confirmDeleteId === chat.id ? (
                <div className="flex items-center gap-1 py-0.5">
                  <span className="flex-1 truncate text-sm text-slate-600">Delete chat?</span>
                  <button
                    onClick={() => confirmDelete(chat.id)}
                    className="rounded px-2 py-1 text-xs font-medium text-red-700 hover:bg-red-50"
                  >
                    Delete
                  </button>
                  <button
                    onClick={() => setConfirmDeleteId(null)}
                    className="rounded px-2 py-1 text-xs text-slate-600 hover:bg-slate-100"
                  >
                    Cancel
                  </button>
                </div>
              ) : (
                <div className="flex items-center gap-1">
                  <button
                    onClick={() => onSelectChat(chat.id)}
                    onDoubleClick={() => startEdit(chat)}
                    className="min-w-0 flex-1 truncate py-0.5 text-left text-sm text-slate-800"
                    title={chat.title}
                  >
                    {chat.title}
                  </button>
                  <div
                    className={`flex shrink-0 items-center transition ${
                      activeChatId === chat.id
                        ? "opacity-100"
                        : "opacity-0 group-hover:opacity-100"
                    }`}
                  >
                    <button
                      onClick={() => startEdit(chat)}
                      className="rounded p-1 text-slate-400 hover:bg-slate-200 hover:text-slate-700"
                      aria-label="Rename chat"
                      title="Rename"
                    >
                      <PencilIcon />
                    </button>
                    <button
                      onClick={() => requestDelete(chat.id)}
                      className="rounded p-1 text-slate-400 hover:bg-red-50 hover:text-red-600"
                      aria-label="Delete chat"
                      title="Delete"
                    >
                      <TrashIcon />
                    </button>
                  </div>
                </div>
              )}
            </div>
          ))
        )}
      </div>
    </aside>
  );
}
