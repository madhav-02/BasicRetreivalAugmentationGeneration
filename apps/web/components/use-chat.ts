"use client";

import { useEffect, useRef, useState } from "react";
import { ask, type Citation } from "@/lib/ask";
import { readConversation } from "@/lib/conversations";
import { messageOf } from "@/lib/errors";

export type Exchange = {
  key: string;
  messageId: string | null;
  question: string;
  text: string;
  /** False when the documents didn't contain an answer. */
  found: boolean | null;
  citations: Citation[];
  state: "writing" | "done" | "unfinished";
  error: string | null;
  /** What is going on, for as long as there is no text yet. */
  status: string;
  helpful: boolean | null;
  note: string;
};

/**
 * The questions and answers of one conversation, and asking the next one.
 * `openId` is read when it first appears; null starts a new conversation.
 */
export function useChat(openId: string | null, onSaved: (id: string) => void) {
  const [exchanges, setExchanges] = useState<Exchange[]>([]);
  const [loading, setLoading] = useState(openId !== null);
  /** The documents to ask within. Empty means all of them. */
  const [chosen, setChosen] = useState<string[]>([]);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const conversation = useRef(openId);
  const asked = useRef(0); // so every new exchange gets its own key
  const request = useRef<AbortController | null>(null);

  // Leaving this conversation stops the answer.
  useEffect(() => () => request.current?.abort(), []);

  useEffect(() => {
    const id = conversation.current;
    if (id === null) return;
    let left = false;
    readConversation(id)
      .then(({ messages, document_ids }) => {
        if (left) return;
        setChosen(document_ids);
        setExchanges(
          messages.map((message) => ({
            key: message.id,
            messageId: message.id,
            question: message.question,
            text: message.answer ?? "",
            found: message.found,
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

  /**
   * Asks within `documentIds`, or in every document if that is empty. The question takes the
   * place of `retried`, one that wasn't answered.
   */
  async function send(
    question: string,
    documentIds: string[],
    retried?: Exchange,
  ) {
    const controller = new AbortController();
    request.current = controller;
    const key = `new-${asked.current++}`;
    const update = (change: (current: Exchange) => Partial<Exchange>) =>
      setExchanges((all) =>
        all.map((e) => (e.key === key ? { ...e, ...change(e) } : e)),
      );

    setAsking(true);
    setExchanges((all) => [
      ...all.filter((e) => e !== retried),
      {
        key,
        // Until it is saved, it is still the one it replaces, in case this fails as well.
        messageId: retried?.messageId ?? null,
        question,
        text: "",
        found: null,
        citations: [],
        state: "writing",
        error: null,
        status: "Searching your documents…",
        helpful: null,
        note: "",
      },
    ]);
    try {
      const parts = ask(question, {
        conversationId: conversation.current,
        documentIds,
        retryOf: retried?.messageId ?? null,
        signal: controller.signal,
      });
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
          const { text, found, citations } = part.answer;
          update(() => ({ text, found, citations, state: "done" }));
        }
      }
    } catch (reason) {
      const error = controller.signal.aborted ? null : messageOf(reason);
      update(() => ({ state: "unfinished", error }));
    } finally {
      setAsking(false);
    }
  }

  return {
    exchanges,
    chosen,
    setChosen,
    loading,
    loadError,
    asking,
    send,
    stop: () => request.current?.abort(),
  };
}
