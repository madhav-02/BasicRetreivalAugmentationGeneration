"use client";

import {
  type FormEvent,
  type KeyboardEvent,
  type ReactNode,
  useEffect,
  useRef,
  useState,
} from "react";
import { ExchangeView } from "@/components/exchange";
import { Icon } from "@/components/icons";
import { type OpenSource, SourcePanel } from "@/components/source";
import { Welcome } from "@/components/start";
import { ErrorText, iconButton, mutedText } from "@/components/ui";
import { useChat } from "@/components/use-chat";

const MAX_QUESTION_LENGTH = 2000; // the API's limit

/** One conversation. `openId` is read when it first appears; null starts a new one. */
export function Chat({
  openId,
  chosen,
  onClearChosen,
  onSaved,
  documentCount,
  onAddDocuments,
  recent,
}: {
  openId: string | null;
  /** The documents to ask within. Empty means all of them. */
  chosen: string[];
  onClearChosen: () => void;
  onSaved: (id: string) => void;
  /** Null while they are loading. */
  documentCount: number | null;
  onAddDocuments: () => void;
  /** Shown below the question box of a new chat. */
  recent: ReactNode;
}) {
  const [question, setQuestion] = useState("");
  const { exchanges, loading, loadError, asking, send, stop } = useChat(
    openId,
    onSaved,
  );
  const [source, setSource] = useState<OpenSource | null>(null);
  const end = useRef<HTMLDivElement | null>(null);

  // Show the newest question when a chat is opened, and when one is asked.
  useEffect(() => {
    if (exchanges.length > 0) end.current?.scrollIntoView({ block: "nearest" });
  }, [exchanges.length]);

  function submit(event: FormEvent) {
    event.preventDefault();
    const asked = question.trim();
    if (asked === "" || asking || loading) return;

    setQuestion("");
    send(asked, chosen);
  }

  function submitOnEnter(event: KeyboardEvent<HTMLTextAreaElement>) {
    // Enter also confirms a word when typing languages such as Japanese.
    if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing)
      return;
    event.preventDefault();
    event.currentTarget.form?.requestSubmit();
  }

  const newChat = !loading && !loadError && exchanges.length === 0;

  return (
    <>
      <section
        aria-label="Chat"
        className={`flex min-h-0 min-w-0 flex-1 flex-col ${newChat ? "justify-center overflow-y-auto" : ""}`}
      >
        <div className={newChat ? "" : "min-h-0 flex-1 overflow-y-auto"}>
          <div className="mx-auto flex w-full max-w-3xl flex-col gap-10 px-5 py-6">
            {loading && <p className="text-sm text-muted">Opening chat…</p>}
            {loadError && <ErrorText>{loadError}</ErrorText>}
            {newChat && (
              <Welcome
                documentCount={documentCount}
                onAddDocuments={onAddDocuments}
              />
            )}
            {exchanges.map((exchange) => (
              <ExchangeView
                key={exchange.key}
                exchange={exchange}
                onOpenSource={setSource}
              />
            ))}
            <div ref={end} />
          </div>
        </div>
        <form
          onSubmit={submit}
          className="mx-auto flex w-full max-w-3xl flex-col gap-2 px-5 pb-4"
        >
          {chosen.length > 0 && (
            <p className={`text-sm ${mutedText}`}>
              Asking only about {chosen.length} chosen{" "}
              {chosen.length === 1 ? "document" : "documents"}.{" "}
              <button type="button" onClick={onClearChosen} className="underline">
                Ask about all
              </button>
            </p>
          )}
          <div className="flex items-end gap-2 rounded-xl border border-line p-2 focus-within:border-accent">
            <textarea
              aria-label={newChat ? "Your question" : "Ask a follow-up"}
              placeholder={newChat ? "Ask about your documents" : "Ask a follow-up"}
              rows={1}
              maxLength={MAX_QUESTION_LENGTH}
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              onKeyDown={submitOnEnter}
              className="field-sizing-content max-h-48 min-w-0 flex-1 resize-none bg-transparent px-2 py-1.5 outline-none"
            />
            {asking ? (
              <button
                key="stop"
                type="button"
                aria-label="Stop"
                onClick={stop}
                className={iconButton}
              >
                <Icon name="stop" />
              </button>
            ) : (
              <button
                key="ask"
                type="submit"
                aria-label="Ask"
                disabled={question.trim() === "" || loading}
                className={iconButton}
              >
                <Icon name="arrowUp" />
              </button>
            )}
          </div>
        </form>
        {newChat && (
          <div className="mx-auto w-full max-w-3xl px-5 py-4">{recent}</div>
        )}
      </section>
      {source !== null && (
        <SourcePanel
          key={`${source.messageId}-${source.citation.number}`}
          source={source}
          onClose={() => setSource(null)}
        />
      )}
    </>
  );
}
