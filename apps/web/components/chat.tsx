"use client";

import {
  type FormEvent,
  type KeyboardEvent,
  type ReactNode,
  useState,
} from "react";
import { DocumentPicker } from "@/components/document-picker";
import { ExchangeView } from "@/components/exchange";
import { Icon } from "@/components/icons";
import { useSidePanel } from "@/components/side-panel";
import { type OpenSource, SourcePanel } from "@/components/source";
import { Welcome } from "@/components/start";
import { ErrorText, iconButton, outlineButton } from "@/components/ui";
import { useChat } from "@/components/use-chat";
import { useFollow } from "@/components/use-follow";
import { type Document, isIndexing } from "@/lib/documents";

const MAX_QUESTION_LENGTH = 2000; // the API's limit

/** One conversation. `openId` is read when it first appears; null starts a new one. */
export function Chat({
  openId,
  onSaved,
  documents,
  onAddDocuments,
  recent,
}: {
  openId: string | null;
  onSaved: (id: string) => void;
  /** Null while they are loading. */
  documents: Document[] | null;
  onAddDocuments: () => void;
  /** Shown below the question box of a new chat. */
  recent: ReactNode;
}) {
  const [question, setQuestion] = useState("");
  const {
    exchanges,
    chosen: remembered,
    setChosen,
    loading,
    loadError,
    asking,
    send,
    stop,
  } = useChat(openId, onSaved);
  const source = useSidePanel<OpenSource>();
  const { scroller, onScroll, follow } = useFollow();

  // Without the ones deleted since.
  const chosen = remembered.filter(
    (id) => documents === null || documents.some((d) => d.id === id),
  );

  function submit(event: FormEvent) {
    event.preventDefault();
    const asked = question.trim();
    if (asked === "" || asking || loading) return;

    setQuestion("");
    follow();
    send(asked, chosen);
  }

  function submitOnEnter(event: KeyboardEvent<HTMLTextAreaElement>) {
    // Enter also confirms a word when typing languages such as Japanese.
    if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing)
      return;
    event.preventDefault();
    event.currentTarget.form?.requestSubmit();
  }

  const unfinished = documents?.filter(isIndexing).length ?? 0;
  const last = exchanges.at(-1);
  const newChat = !loading && !loadError && exchanges.length === 0;

  return (
    <>
      <section
        aria-label="Chat"
        className={`flex min-h-0 min-w-0 flex-1 flex-col ${newChat ? "justify-center overflow-y-auto" : ""}`}
      >
        <div
          ref={scroller}
          onScroll={onScroll}
          className={newChat ? "" : "min-h-0 flex-1 overflow-y-auto"}
        >
          <div className="mx-auto flex w-full max-w-3xl flex-col gap-10 px-5 py-6">
            {loading && <p className="text-sm text-muted">Opening chat…</p>}
            {loadError && <ErrorText>{loadError}</ErrorText>}
            {newChat && (
              <Welcome
                documentCount={documents?.length ?? null}
                onAddDocuments={onAddDocuments}
              />
            )}
            {exchanges.map((exchange) => (
              <ExchangeView
                key={exchange.key}
                exchange={exchange}
                onOpenSource={source.open}
              />
            ))}
            {last?.state === "unfinished" && (
              <div className="-mt-6 text-sm">
                <button
                  type="button"
                  onClick={() => {
                    follow();
                    send(last.question, chosen, last);
                  }}
                  className={outlineButton}
                >
                  Try again
                </button>
              </div>
            )}
            {last?.state === "done" && last.found === false && (
              <div className="-mt-6 flex flex-wrap gap-2 text-sm">
                {chosen.length > 0 && (
                  <button
                    type="button"
                    disabled={asking}
                    onClick={() => {
                      setChosen([]);
                      follow();
                      send(last.question, []);
                    }}
                    className={outlineButton}
                  >
                    Search all documents
                  </button>
                )}
                <button
                  type="button"
                  onClick={onAddDocuments}
                  className={outlineButton}
                >
                  Add a document
                </button>
              </div>
            )}
          </div>
        </div>
        <form
          onSubmit={submit}
          className="mx-auto flex w-full max-w-3xl flex-col gap-2 px-5 pb-4"
        >
          {unfinished > 0 && (
            <p role="status" className="text-sm text-warning">
              {unfinished === 1
                ? "1 document is still being prepared, so it isn't searched yet."
                : `${unfinished} documents are still being prepared, so they aren't searched yet.`}
            </p>
          )}
          <div className="flex flex-col gap-1 rounded-xl border border-line p-2 transition-colors focus-within:border-muted/60">
            <textarea
              aria-label={newChat ? "Your question" : "Ask a follow-up"}
              placeholder={newChat ? "Ask about your documents" : "Ask a follow-up"}
              rows={1}
              maxLength={MAX_QUESTION_LENGTH}
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              onKeyDown={submitOnEnter}
              className="field-sizing-content max-h-48 resize-none bg-transparent px-2 py-1.5 outline-none"
            />
            <div className="flex items-end justify-between gap-2">
              <DocumentPicker
                documents={documents ?? []}
                chosen={chosen}
                onChange={setChosen}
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
          </div>
        </form>
        {newChat && (
          <div className="mx-auto w-full max-w-3xl px-5 py-4">{recent}</div>
        )}
      </section>
      {source.shown !== null && (
        <SourcePanel
          source={source.shown}
          closing={source.closing}
          onClose={source.close}
        />
      )}
    </>
  );
}
