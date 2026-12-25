"use client";

import {
  type FormEvent,
  type KeyboardEvent,
  type ReactNode,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import { DocumentPicker } from "@/components/document-picker";
import { ExchangeView } from "@/components/exchange";
import { Icon } from "@/components/icons";
import { type OpenSource, SLIDE_MS, SourcePanel } from "@/components/source";
import { Welcome } from "@/components/start";
import { ErrorText, iconButton, outlineButton } from "@/components/ui";
import { useChat } from "@/components/use-chat";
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
  const [source, setSource] = useState<OpenSource | null>(null);
  const [closingSource, setClosingSource] = useState(false);
  const end = useRef<HTMLDivElement | null>(null);

  // Show the newest question when a chat is opened, and when one is asked.
  useEffect(() => {
    if (exchanges.length > 0) end.current?.scrollIntoView({ block: "nearest" });
  }, [exchanges.length]);

  // Without the ones deleted since.
  const chosen = remembered.filter(
    (id) => documents === null || documents.some((d) => d.id === id),
  );

  const openSource = useCallback((opened: OpenSource) => {
    setSource(opened);
    setClosingSource(false);
  }, []);

  // The panel stays until it has slid out, unless another source is opened meanwhile.
  useEffect(() => {
    if (!closingSource) return;
    const timer = setTimeout(() => {
      setSource(null);
      setClosingSource(false);
    }, SLIDE_MS);
    return () => clearTimeout(timer);
  }, [closingSource]);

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

  const unfinished = documents?.filter(isIndexing).length ?? 0;
  const last = exchanges.at(-1);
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
                documentCount={documents?.length ?? null}
                onAddDocuments={onAddDocuments}
              />
            )}
            {exchanges.map((exchange) => (
              <ExchangeView
                key={exchange.key}
                exchange={exchange}
                onOpenSource={openSource}
              />
            ))}
            {last?.state === "done" && last.found === false && (
              <div className="-mt-6 flex flex-wrap gap-2 text-sm">
                {chosen.length > 0 && (
                  <button
                    type="button"
                    disabled={asking}
                    onClick={() => {
                      setChosen([]);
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
            <div ref={end} />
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
          <div className="flex flex-col gap-1 rounded-xl border border-line p-2 focus-within:border-accent">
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
      {source !== null && (
        <SourcePanel
          source={source}
          closing={closingSource}
          onClose={() => setClosingSource(true)}
        />
      )}
    </>
  );
}
