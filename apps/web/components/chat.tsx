"use client";

import {
  type FormEvent,
  type KeyboardEvent,
  useEffect,
  useRef,
  useState,
} from "react";
import { type Answer, ask, type Citation, pageLabel } from "@/lib/ask";
import { messageOf } from "@/lib/errors";

const MAX_QUESTION_LENGTH = 2000; // the API's limit

type Exchange = {
  question: string;
  text: string;
  answer: Answer | null;
  error: string | null;
  stopped: boolean;
};

function Sources({ citations }: { citations: Citation[] }) {
  return (
    <div className="text-sm">
      <h3 className="font-medium">Sources</h3>
      <ol className="mt-1 flex flex-col gap-1 text-neutral-600 dark:text-neutral-400">
        {citations.map((citation) => {
          const pages = pageLabel(citation);
          return (
            <li key={citation.number} className="wrap-anywhere">
              [{citation.number}] {citation.filename}
              {pages !== null && `, ${pages}`}
            </li>
          );
        })}
      </ol>
    </div>
  );
}

export function Ask() {
  const [question, setQuestion] = useState("");
  const [exchange, setExchange] = useState<Exchange | null>(null);
  const [asking, setAsking] = useState(false);
  const request = useRef<AbortController | null>(null);

  // Leaving the page stops the answer.
  useEffect(() => () => request.current?.abort(), []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const asked = question.trim();
    if (asked === "" || asking) return;

    const controller = new AbortController();
    request.current = controller;
    const update = (change: (current: Exchange) => Partial<Exchange>) =>
      setExchange((current) => current && { ...current, ...change(current) });

    setAsking(true);
    setExchange({
      question: asked,
      text: "",
      answer: null,
      error: null,
      stopped: false,
    });
    try {
      for await (const part of ask(asked, controller.signal)) {
        if (part.type === "text") {
          update((current) => ({ text: current.text + part.text }));
        } else {
          update(() => ({ text: part.answer.text, answer: part.answer }));
        }
      }
    } catch (reason) {
      if (controller.signal.aborted) update(() => ({ stopped: true }));
      else update(() => ({ error: messageOf(reason) }));
    } finally {
      setAsking(false);
    }
  }

  function submitOnEnter(event: KeyboardEvent<HTMLTextAreaElement>) {
    // Enter also confirms a word when typing languages such as Japanese.
    if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing)
      return;
    event.preventDefault();
    event.currentTarget.form?.requestSubmit();
  }

  const button =
    "self-end rounded-md bg-foreground px-3 py-1.5 text-sm font-medium text-background disabled:opacity-60";

  return (
    <section aria-label="Ask a question" className="flex flex-col gap-6">
      <form onSubmit={submit} className="flex flex-col gap-2">
        <label htmlFor="question" className="text-sm font-medium">
          Your question
        </label>
        <textarea
          id="question"
          rows={3}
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
            onClick={() => request.current?.abort()}
            className={button}
          >
            Stop
          </button>
        ) : (
          <button
            key="ask"
            type="submit"
            disabled={question.trim() === ""}
            className={button}
          >
            Ask
          </button>
        )}
      </form>

      {exchange && (
        <article className="flex flex-col gap-3" aria-busy={asking}>
          <h2 className="font-semibold wrap-anywhere">{exchange.question}</h2>
          <div aria-live="polite" className="flex flex-col gap-3">
            {exchange.text !== "" && (
              <p className="leading-relaxed wrap-anywhere whitespace-pre-wrap">
                {exchange.text}
              </p>
            )}
            {asking && exchange.text === "" && (
              <p className="text-sm text-neutral-600 dark:text-neutral-400">
                Searching your documents…
              </p>
            )}
            {exchange.stopped && (
              <p className="text-sm text-neutral-600 dark:text-neutral-400">
                Stopped. This answer isn&apos;t complete.
              </p>
            )}
            {exchange.error && (
              <p role="alert" className="text-sm text-red-700 dark:text-red-400">
                {exchange.error}
              </p>
            )}
            {exchange.answer && exchange.answer.citations.length > 0 && (
              <Sources citations={exchange.answer.citations} />
            )}
          </div>
        </article>
      )}
    </section>
  );
}
