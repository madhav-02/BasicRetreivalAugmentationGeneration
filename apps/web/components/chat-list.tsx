"use client";

import { useState } from "react";
import { dangerText, ErrorText, smallButton } from "@/components/ui";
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
  /** The chat on screen, if any. */
  openId: string | null;
  onOpen: (id: string) => void;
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
      <h2 id="chats" className="font-semibold">
        Chat history
      </h2>
      {problem && (
        <ErrorText>{problem}</ErrorText>
      )}
      {chats === null ? (
        !error && <p className="text-sm text-muted">Loading…</p>
      ) : chats.length === 0 ? (
        <p className="text-sm text-muted">
          Your chats will be kept here.
        </p>
      ) : (
        <ul className="flex flex-col gap-1">
          {chats.map(({ id, title }) => (
            <li
              key={id}
              className={`flex items-center gap-1 rounded-md px-2 py-1 ${id === openId ? "bg-line" : "hover:bg-line/50"}`}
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
