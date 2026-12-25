"use client";

import { useState } from "react";
import { dangerText, ErrorText, primaryButton, smallButton } from "@/components/ui";
import { type Conversation, deleteConversation } from "@/lib/conversations";
import { messageOf } from "@/lib/errors";

export function ChatList({
  chats,
  error,
  openId,
  onOpen,
  onDeleted,
}: {
  chats: Conversation[] | null;
  error: string | null;
  openId: string | null;
  onOpen: (id: string | null) => void;
  onDeleted: (id: string) => void;
}) {
  const [confirming, setConfirming] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  async function remove(id: string) {
    setConfirming(null);
    setDeleteError(null);
    try {
      await deleteConversation(id);
      onDeleted(id);
    } catch (reason) {
      setDeleteError(messageOf(reason));
    }
  }

  const problem = deleteError ?? error;
  return (
    <nav aria-labelledby="chats" className="flex flex-col gap-3">
      <div className="flex items-center justify-between gap-4">
        <h2 id="chats" className="text-lg font-semibold">
          Chats
        </h2>
        <button
          type="button"
          onClick={() => onOpen(null)}
          className={primaryButton}
        >
          New chat
        </button>
      </div>
      {problem && (
        <ErrorText>{problem}</ErrorText>
      )}
      {chats === null ? (
        !error && <p className="text-sm text-neutral-500">Loading…</p>
      ) : chats.length === 0 ? (
        <p className="text-sm text-neutral-600 dark:text-neutral-400">
          Your chats will be kept here.
        </p>
      ) : (
        <ul className="flex max-h-80 flex-col gap-1 overflow-y-auto">
          {chats.map(({ id, title }) => (
            <li
              key={id}
              className={`flex items-center gap-1 rounded-md px-2 py-1 ${id === openId ? "bg-neutral-100 dark:bg-neutral-900" : ""}`}
            >
              <button
                type="button"
                onClick={() => onOpen(id)}
                aria-current={id === openId ? "page" : undefined}
                title={title}
                className="min-w-0 flex-1 truncate text-left text-sm"
              >
                {title}
              </button>
              {confirming === id ? (
                <>
                  <button
                    type="button"
                    onClick={() => remove(id)}
                    className={`${smallButton} ${dangerText}`}
                  >
                    Delete
                  </button>
                  <button
                    type="button"
                    onClick={() => setConfirming(null)}
                    className={smallButton}
                  >
                    Keep
                  </button>
                </>
              ) : (
                <button
                  type="button"
                  onClick={() => setConfirming(id)}
                  aria-label={`Delete “${title}”`}
                  className={smallButton}
                >
                  ×
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </nav>
  );
}
