"use client";

import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { Chat } from "@/components/chat";
import { ChatList } from "@/components/chat-list";
import { Documents } from "@/components/documents";
import { type Conversation, listConversations } from "@/lib/conversations";
import { messageOf } from "@/lib/errors";

/** Keeps the open chat in the address, so reloading the page returns to it. */
function showInAddress(id: string | null) {
  window.history.replaceState(null, "", id === null ? "/" : `/?chat=${id}`);
}

export function Workspace() {
  const fromAddress = useSearchParams().get("chat");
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
    showInAddress(id);
  }

  const saved = useCallback(
    (id: string) => {
      setOpen((current) => ({ ...current, id }));
      showInAddress(id);
      refresh();
    },
    [refresh],
  );

  return (
    <div className="flex flex-1 flex-col gap-8 md:flex-row-reverse">
      <Chat
        key={open.key}
        openId={open.id}
        chosen={chosen}
        onClearChosen={() => setChosen([])}
        onSaved={saved}
      />
      <aside className="flex flex-col gap-8 md:w-72 md:shrink-0">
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
        <Documents
          chosen={chosen}
          onChoose={(id, yes) =>
            setChosen((ids) => {
              const others = ids.filter((other) => other !== id);
              return yes ? [...others, id] : others;
            })
          }
        />
      </aside>
    </div>
  );
}
