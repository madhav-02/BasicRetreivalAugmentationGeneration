"use client";

import { useSearchParams } from "next/navigation";
import { type ReactNode, useCallback, useEffect, useState } from "react";
import { Bar, type View } from "@/components/bar";
import { Chat } from "@/components/chat";
import { ChatList } from "@/components/chat-list";
import { Documents } from "@/components/documents";
import { useDocuments } from "@/components/use-documents";
import { RecentChats } from "@/components/start";
import { type Conversation, listConversations } from "@/lib/conversations";
import { messageOf } from "@/lib/errors";

/** Changes the address without loading a page. What isn't mentioned stays as it is. */
function changeAddress(
  { chat, view }: { chat?: string | null; view?: View },
  how: "pushState" | "replaceState" = "replaceState",
) {
  const address = new URLSearchParams(window.location.search);
  if (chat === null) address.delete("chat");
  else if (chat !== undefined) address.set("chat", chat);
  if (view === "chat") address.delete("view");
  else if (view !== undefined) address.set("view", view);
  window.history[how](null, "", address.size === 0 ? "/" : `/?${address}`);
}

/** The whole app. `children` is shown at the end of the bar. */
export function Workspace({ children }: { children: ReactNode }) {
  // Kept in the address, so that reloading and the Back button work.
  const address = useSearchParams();
  const fromAddress = address.get("chat");
  const view: View = address.get("view") === "documents" ? "documents" : "chat";
  const [chatsOpen, setChatsOpen] = useState(false);
  const { documents, error: documentsError, reload } = useDocuments();
  // A new key gives a fresh Chat. It stays the same when a new chat gets its id, because
  // that happens while its first answer is being written.
  const [open, setOpen] = useState({ key: 0, id: fromAddress });
  const [chats, setChats] = useState<Conversation[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [chosen, setChosen] = useState<string[]>([]);

  const refresh = useCallback(async () => {
    try {
      setChats(await listConversations());
      setError(null);
    } catch (reason) {
      setError(messageOf(reason));
    }
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- only after the reply
    refresh();
  }, [refresh]);

  function show(id: string | null) {
    setOpen((current) => ({ key: current.key + 1, id }));
    changeAddress({ chat: id, view: "chat" });
    // On a phone the list covers the chat.
    if (!window.matchMedia("(min-width: 48rem)").matches) setChatsOpen(false);
  }

  function showDocuments() {
    if (view !== "documents") changeAddress({ view: "documents" }, "pushState");
  }

  const saved = useCallback(
    (id: string) => {
      setOpen((current) => ({ ...current, id }));
      changeAddress({ chat: id });
      refresh();
    },
    [refresh],
  );

  return (
    <div className="flex min-h-0 flex-1 flex-col md:flex-row">
      <Bar
        view={view}
        chatsOpen={chatsOpen}
        onNewChat={() => show(null)}
        onToggleChats={() => setChatsOpen((shown) => !shown)}
        onDocuments={showDocuments}
      >
        {children}
      </Bar>
      <div className="relative flex min-h-0 min-w-0 flex-1">
        {chatsOpen && (
          <aside className="absolute inset-0 z-10 overflow-y-auto border-r border-line bg-surface p-4 md:static md:w-64 md:shrink-0">
            <ChatList
              chats={chats}
              error={error}
              openId={open.id}
              onOpen={show}
              onDeleted={(id) => {
                if (id === open.id) show(null);
                refresh();
              }}
            />
          </aside>
        )}
        {/* Only hidden, so an answer being written carries on. */}
        <main
          className={`min-w-0 flex-1 ${view === "chat" ? "flex" : "hidden"}`}
        >
          <Chat
            key={open.key}
            openId={open.id}
            chosen={chosen}
            onClearChosen={() => setChosen([])}
            onSaved={saved}
            documentCount={documents?.length ?? null}
            onAddDocuments={showDocuments}
            recent={<RecentChats chats={chats ?? []} onOpen={show} />}
          />
        </main>
        {view === "documents" && (
          <main className="min-w-0 flex-1 overflow-y-auto">
            <div className="mx-auto w-full max-w-3xl px-5 py-6">
              <Documents
                documents={documents}
                error={documentsError}
                reload={reload}
                chosen={chosen}
                onChoose={(id, yes) =>
                  setChosen((ids) => {
                    const others = ids.filter((other) => other !== id);
                    return yes ? [...others, id] : others;
                  })
                }
              />
            </div>
          </main>
        )}
      </div>
    </div>
  );
}
