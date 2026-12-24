"use client";

import Link from "next/link";
import {
  type FormEvent,
  type KeyboardEvent,
  useEffect,
  useRef,
  useState,
} from "react";
import { Feedback } from "@/components/feedback";
import { Source } from "@/components/source";
import { ask, type Citation } from "@/lib/ask";
import { readConversation } from "@/lib/conversations";
import { messageOf } from "@/lib/errors";
import { AnswerText } from "@/lib/markdown";

const MAX_QUESTION_LENGTH = 2000; // the API's limit

type Exchange = {
  key: string;
  messageId: string | null;
  question: string;
  text: string;
  citations: Citation[];
  state: "writing" | "done" | "unfinished";
  error: string | null;
  /** What is going on, for as long as there is no text yet. */
  status: string;
  helpful: boolean | null;
  note: string;
};

function Sources({
  citations,
  messageId,
}: {
  citations: Citation[];
  messageId: string | null;
}) {
  return (
    <div className="text-sm">
      <h3 className="font-medium">Sources</h3>
      <ol className="mt-1 flex flex-col gap-1 text-neutral-600 dark:text-neutral-400">
        {citations.map((citation) => (
          <li key={citation.number} className="wrap-anywhere">
            <Source citation={citation} messageId={messageId} />
          </li>
        ))}
      </ol>
    </div>
  );
}

function ExchangeView({ exchange }: { exchange: Exchange }) {
  const { question, text, citations, state, error } = exchange;
  return (
    <article className="flex flex-col gap-3" aria-busy={state === "writing"}>
      <h2 className="font-semibold wrap-anywhere whitespace-pre-wrap">
        {question}
      </h2>
      <div aria-live="polite" className="flex flex-col gap-3">
        {text !== "" && <AnswerText text={text} />}
        {state === "writing" && text === "" && (
          <p className="text-sm text-neutral-600 dark:text-neutral-400">
            {exchange.status}
          </p>
        )}
        {state === "unfinished" && error === null && (
          <p className="text-sm text-neutral-600 dark:text-neutral-400">
            {text === "" ? "This wasn't answered." : "This answer isn't complete."}
          </p>
        )}
        {error && (
          <p role="alert" className="text-sm text-red-700 dark:text-red-400">
            {error}
          </p>
        )}
        {citations.length > 0 && <Sources citations={citations} messageId={exchange.messageId} />}
      </div>
      {state === "done" && exchange.messageId !== null && (
        <Feedback
          messageId={exchange.messageId}
          initialHelpful={exchange.helpful}
          initialNote={exchange.note}
        />
      )}
      {state !== "writing" && exchange.messageId !== null && (
        <Link
          href={`/answers/${exchange.messageId}`}
          className="self-start text-sm text-neutral-600 underline underline-offset-2 dark:text-neutral-400"
        >
          How was this answered?
        </Link>
      )}
    </article>
  );
}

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
  const [exchanges, setExchanges] = useState<Exchange[]>([]);
  const [loading, setLoading] = useState(openId !== null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const conversation = useRef(openId);
  const request = useRef<AbortController | null>(null);
  const end = useRef<HTMLDivElement | null>(null);

  // Leaving this conversation stops the answer.
  useEffect(() => () => request.current?.abort(), []);

  useEffect(() => {
    const id = conversation.current;
    if (id === null) return;
    let left = false;
    readConversation(id)
      .then((messages) => {
        if (left) return;
        setExchanges(
          messages.map((message) => ({
            key: message.id,
            messageId: message.id,
            question: message.question,
            text: message.answer ?? "",
            citations: message.citations,
            state: message.answer === null ? "unfinished" : "done",
            error: null,
            status: "",
            helpful: message.helpful,
            note: message.feedback_note ?? "",
          })),
        );
      })
      .catch((reason) => {
        if (!left) setLoadError(messageOf(reason));
      })
      .finally(() => {
        if (!left) setLoading(false);
      });
    return () => {
      left = true;
    };
  }, []);

  // Show the newest question when a chat is opened, and when one is asked.
  useEffect(() => {
    if (exchanges.length > 0) end.current?.scrollIntoView({ block: "nearest" });
  }, [exchanges.length]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const asked = question.trim();
    if (asked === "" || asking || loading) return;

    const controller = new AbortController();
    request.current = controller;
    const key = `new-${exchanges.length}`;
    const update = (change: (current: Exchange) => Partial<Exchange>) =>
      setExchanges((all) =>
        all.map((e) => (e.key === key ? { ...e, ...change(e) } : e)),
      );

    setAsking(true);
    setQuestion("");
    setExchanges((all) => [
      ...all,
      {
        key,
        messageId: null,
        question: asked,
        text: "",
        citations: [],
        state: "writing",
        error: null,
        status: "Searching your documents…",
        helpful: null,
        note: "",
      },
    ]);
    try {
      const parts = ask(
        asked,
        conversation.current,
        chosen,
        controller.signal,
      );
      for await (const part of parts) {
        if (part.type === "saved") {
          conversation.current = part.conversationId;
          update(() => ({ messageId: part.messageId }));
          onSaved(part.conversationId);
        } else if (part.type === "status") {
          update(() => ({ status: part.message }));
        } else if (part.type === "text") {
          update((current) => ({ text: current.text + part.text }));
        } else {
          const { text, citations } = part.answer;
          update(() => ({ text, citations, state: "done" }));
        }
      }
    } catch (reason) {
      const error = controller.signal.aborted ? null : messageOf(reason);
      update(() => ({ state: "unfinished", error }));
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
    <section aria-label="Chat" className="flex min-w-0 flex-1 flex-col gap-6">
      {loading && <p className="text-sm text-neutral-500">Opening chat…</p>}
      {loadError && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-400">
          {loadError}
        </p>
      )}
      {!loading && !loadError && exchanges.length === 0 && (
        <p className="text-neutral-600 dark:text-neutral-400">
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
          <p className="text-sm text-neutral-600 dark:text-neutral-400">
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
            onClick={() => request.current?.abort()}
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
