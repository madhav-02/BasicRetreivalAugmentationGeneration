"use client";

import type { ReactNode } from "react";
import { Icon, type IconName } from "@/components/icons";
import { useDropdown } from "@/components/use-dropdown";
import type { Conversation } from "@/lib/conversations";

export type View = "chat" | "documents";

function BarButton({
  icon,
  label,
  active = false,
  expanded,
  onClick,
}: {
  icon: IconName;
  label: string;
  /** This is where you are. Only one button at a time, so it stays clear. */
  active?: boolean;
  /** For a button that opens and closes something. */
  expanded?: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-current={active ? "page" : undefined}
      aria-expanded={expanded}
      className={`flex flex-col items-center gap-0.5 rounded-md px-2 py-1.5 text-[11px] hover:bg-line ${active ? "bg-line" : "text-muted"}`}
    >
      <Icon name={icon} />
      {label}
    </button>
  );
}

/** Opens a small list of the pinned chats. */
function PinnedChats({
  chats,
  onOpen,
}: {
  chats: Conversation[];
  onOpen: (id: string) => void;
}) {
  const { open, setOpen, area, onKeyDown } = useDropdown();
  return (
    <div ref={area} onKeyDown={onKeyDown} className="relative flex flex-col">
      <BarButton
        icon="pin"
        label="Pinned"
        expanded={open}
        onClick={() => setOpen((shown) => !shown)}
      />
      {open && (
        <div className="absolute top-full right-0 z-40 mt-2 max-h-80 w-60 overflow-y-auto rounded-xl border border-line bg-background p-1 text-sm shadow-lg md:top-0 md:right-auto md:left-full md:mt-0 md:ml-3">
          {chats.length === 0 ? (
            <p className="px-2.5 py-2 text-muted">
              No pinned chats yet. Open the chat history and choose the pin next to
              a chat.
            </p>
          ) : (
            <ul aria-label="Pinned chats">
              {chats.map(({ id, title }) => (
                <li key={id}>
                  <button
                    type="button"
                    title={title}
                    onClick={() => {
                      setOpen(false);
                      onOpen(id);
                    }}
                    className="block w-full truncate rounded-lg px-2.5 py-2 text-left hover:bg-surface"
                  >
                    {title}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

/** The way around the app: down the left side, or along the top on a phone. */
export function Bar({
  view,
  chatsOpen,
  pinned,
  onNewChat,
  onChats,
  onDocuments,
  onOpenChat,
  children,
}: {
  view: View;
  chatsOpen: boolean;
  pinned: Conversation[];
  onNewChat: () => void;
  onChats: () => void;
  onDocuments: () => void;
  onOpenChat: (id: string) => void;
  /** Shown at the end of the bar. */
  children: ReactNode;
}) {
  return (
    <nav
      aria-label="Main"
      className="flex shrink-0 items-center gap-1 border-b border-line bg-surface p-1.5 md:w-20 md:flex-col md:items-stretch md:border-r md:border-b-0 md:py-3"
    >
      <BarButton icon="plus" label="New chat" onClick={onNewChat} />
      <BarButton
        icon="chat"
        label="Chats"
        active={view === "chat"}
        expanded={chatsOpen}
        onClick={onChats}
      />
      <BarButton
        icon="folder"
        label="Documents"
        active={view === "documents"}
        onClick={onDocuments}
      />
      <PinnedChats chats={pinned} onOpen={onOpenChat} />
      <div className="ml-auto px-2 md:mt-auto md:ml-0 md:self-center">
        {children}
      </div>
    </nav>
  );
}
