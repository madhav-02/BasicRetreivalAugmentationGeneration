"use client";

import {
  type FormEvent,
  type KeyboardEvent,
  useEffect,
  useRef,
  useState,
} from "react";
import { ExchangeView } from "@/components/exchange";
import { ErrorText, mutedText, primaryButton } from "@/components/ui";
import { useChat } from "@/components/use-chat";

const MAX_QUESTION_LENGTH = 2000; // the API's limit

/** One conversation. `openId` is read when it first appears; null starts a new one. */
export function Chat({
  openId,
  chosen,
  onClearChosen,
  onSaved,
}: {
  openId: string | null;
  /** The documents to ask within. Empty means all of them. */
  chosen: string[];
  onClearChosen: () => void;
  onSaved: (id: string) => void;
}) {
  const [question, setQuestion] = useState("");
  const { exchanges, loading, loadError, asking, send, stop } = useChat(
    openId,
    onSaved,
  );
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

  const button = `self-end ${primaryButton} disabled:opacity-60`;

  return (
    <section aria-label="Chat" className="flex min-w-0 flex-1 flex-col gap-6">
      {loading && <p className="text-sm text-neutral-500">Opening chat…</p>}
      {loadError && <ErrorText>{loadError}</ErrorText>}
      {!loading && !loadError && exchanges.length === 0 && (
        <p className={mutedText}>
          Answers come only from your documents, with the pages they came from.
        </p>
      )}
      <div className="flex flex-col gap-10">
        {exchanges.map((exchange) => (
          <ExchangeView key={exchange.key} exchange={exchange} />
        ))}
        <div ref={end} className="scroll-mb-48" />
      </div>
      <form
        onSubmit={submit}
        className="sticky bottom-0 mt-auto flex flex-col gap-2 bg-background py-4"
      >
        <label htmlFor="question" className="text-sm font-medium">
          {exchanges.length === 0 ? "Your question" : "Ask a follow-up"}
        </label>
        {chosen.length > 0 && (
          <p className={`text-sm ${mutedText}`}>
            Asking only about {chosen.length} chosen{" "}
            {chosen.length === 1 ? "document" : "documents"}.{" "}
            <button type="button" onClick={onClearChosen} className="underline">
              Ask about all
            </button>
          </p>
        )}
        <textarea
          id="question"
          rows={2}
          maxLength={MAX_QUESTION_LENGTH}
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          onKeyDown={submitOnEnter}
          className="resize-y rounded-md border border-neutral-300 bg-transparent p-3 dark:border-neutral-700"
        />
        {asking ? (
          <button
            key="stop"
            type="button"
            onClick={stop}
            className={button}
          >
            Stop
          </button>
        ) : (
          <button
            key="ask"
            type="submit"
            disabled={question.trim() === "" || loading}
            className={button}
          >
            Ask
          </button>
        )}
      </form>
    </section>
  );
}
