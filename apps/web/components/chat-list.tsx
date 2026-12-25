"use client";

import { type FormEvent, useState } from "react";
import { Icon } from "@/components/icons";
import { dangerText, ErrorText, smallButton } from "@/components/ui";
import {
  changeConversation,
  type Conversation,
  deleteConversation,
} from "@/lib/conversations";
import { messageOf } from "@/lib/errors";

const MAX_TITLE_LENGTH = 80; // the API's limit

export function ChatList({
  chats,
  error,
  openId,
  onOpen,
  onChanged,
  onDeleted,
}: {
  chats: Conversation[] | null;
  error: string | null;
  /** The chat on screen, if any. */
  openId: string | null;
  onOpen: (id: string) => void;
  /** Settles once the list shows the change. */
  onChanged: () => Promise<void>;
  onDeleted: (id: string) => void;
}) {
  const [changeError, setChangeError] = useState<string | null>(null);

  /** Whether it worked. If not, the reason is shown. */
  async function attempt(change: () => Promise<void>): Promise<boolean> {
    setChangeError(null);
    try {
      await change();
      return true;
    } catch (reason) {
      setChangeError(messageOf(reason));
      return false;
    }
  }

  const change = (id: string, changes: Parameters<typeof changeConversation>[1]) =>
    attempt(async () => {
      await changeConversation(id, changes);
      await onChanged();
    });

  const problem = changeError ?? error;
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
          {chats.map(({ id, title, pinned }) => (
            <ChatRow
              key={id}
              title={title}
              pinned={pinned}
              current={id === openId}
              onOpen={() => onOpen(id)}
              onPin={() => change(id, { pinned: !pinned })}
              onRename={(wanted) => change(id, { title: wanted })}
              onDelete={() =>
                attempt(async () => {
                  await deleteConversation(id);
                  onDeleted(id);
                })
              }
            />
          ))}
        </ul>
      )}
    </nav>
  );
}

function ChatRow({
  title,
  pinned,
  current,
  onOpen,
  onPin,
  onRename,
  onDelete,
}: {
  title: string;
  pinned: boolean;
  current: boolean;
  onOpen: () => void;
  /** Pins it, or takes the pin away. */
  onPin: () => void;
  /** Whether it was renamed. */
  onRename: (title: string) => Promise<boolean>;
  onDelete: () => void;
}) {
  const [mode, setMode] = useState<"shown" | "renaming" | "confirming">("shown");

  if (mode === "renaming") {
    return (
      <li>
        <RenameForm
          title={title}
          onRename={onRename}
          onClose={() => setMode("shown")}
        />
      </li>
    );
  }
  return (
    <li
      className={`flex items-center gap-1 rounded-md px-2 py-1 ${current ? "bg-line" : "hover:bg-line/50"}`}
    >
      <button
        type="button"
        onClick={onOpen}
        aria-current={current ? "page" : undefined}
        title={title}
        className="min-w-0 flex-1 truncate text-left text-sm"
      >
        {title}
      </button>
      {mode === "confirming" ? (
        <>
          <button
            type="button"
            onClick={() => {
              setMode("shown");
              onDelete();
            }}
            className={`${smallButton} ${dangerText}`}
          >
            Delete
          </button>
          <button
            type="button"
            onClick={() => setMode("shown")}
            className={smallButton}
          >
            Keep
          </button>
        </>
      ) : (
        <>
          <button
            type="button"
            onClick={onPin}
            aria-pressed={pinned}
            aria-label={`Pin “${title}”`}
            title={pinned ? "Unpin" : "Pin"}
            className={smallButton}
          >
            <Icon name="pin" size={14} filled={pinned} />
          </button>
          <button
            type="button"
            onClick={() => setMode("renaming")}
            aria-label={`Rename “${title}”`}
            title="Rename"
            className={smallButton}
          >
            <Icon name="pencil" size={14} />
          </button>
          <button
            type="button"
            onClick={() => setMode("confirming")}
            aria-label={`Delete “${title}”`}
            title="Delete"
            className={smallButton}
          >
            <Icon name="close" size={14} />
          </button>
        </>
      )}
    </li>
  );
}

/** Enter saves the new name, and Escape keeps the old one. */
function RenameForm({
  title,
  onRename,
  onClose,
}: {
  title: string;
  onRename: (title: string) => Promise<boolean>;
  onClose: () => void;
}) {
  const [name, setName] = useState(title);
  const [saving, setSaving] = useState(false);
  const wanted = name.trim();

  async function save(event: FormEvent) {
    event.preventDefault();
    if (wanted === "" || saving) return;
    if (wanted !== title) {
      setSaving(true);
      const renamed = await onRename(wanted);
      setSaving(false);
      if (!renamed) return;
    }
    onClose();
  }

  return (
    <form onSubmit={save} className="flex items-center gap-1">
      <input
        autoFocus
        aria-label="Name of this chat"
        maxLength={MAX_TITLE_LENGTH}
        value={name}
        onFocus={(event) => event.currentTarget.select()}
        onChange={(event) => setName(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Escape" && !event.nativeEvent.isComposing) onClose();
        }}
        className="min-w-0 flex-1 rounded-md border border-line bg-background px-2 py-1 text-sm"
      />
      <button
        type="submit"
        aria-label="Save name"
        title="Save"
        disabled={wanted === "" || saving}
        className={smallButton}
      >
        <Icon name="check" size={14} />
      </button>
      <button
        type="button"
        aria-label="Keep the old name"
        title="Cancel"
        onClick={onClose}
        className={smallButton}
      >
        <Icon name="close" size={14} />
      </button>
    </form>
  );
}
