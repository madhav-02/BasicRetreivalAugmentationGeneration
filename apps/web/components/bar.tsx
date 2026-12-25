import type { ReactNode } from "react";
import { Icon, type IconName } from "@/components/icons";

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

/** The way around the app: down the left side, or along the top on a phone. */
export function Bar({
  view,
  chatsOpen,
  onNewChat,
  onChats,
  onDocuments,
  children,
}: {
  view: View;
  chatsOpen: boolean;
  onNewChat: () => void;
  onChats: () => void;
  onDocuments: () => void;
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
      <div className="ml-auto px-2 md:mt-auto md:ml-0 md:self-center">
        {children}
      </div>
    </nav>
  );
}
