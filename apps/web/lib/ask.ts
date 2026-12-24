/** Asking a question from the browser, and reading the answer as it is written. */

import { failure } from "./errors.ts";
import { readEvents } from "./sse.ts";

export type Citation = {
  number: number;
  /** Null once the document is deleted. */
  document_id: string | null;
  filename: string;
  page_start: number | null;
  page_end: number | null;
  /** Section titles above the passage, outermost first. */
  headings: string[];
  /** The passage that was cited. */
  text: string;
};

export type Answer = {
  text: string;
  found: boolean;
  citations: Citation[];
};

export type AnswerEvent =
  /** The question is stored. Ask the next one in the same conversation. */
  | { type: "saved"; conversationId: string; messageId: string }
  /** What is going on, for as long as there is no text yet. */
  | { type: "status"; message: string }
  | { type: "text"; text: string }
  /** The finished answer. Its text replaces the pieces shown so far. */
  | { type: "done"; answer: Answer };

/**
 * Yields where the question was saved, the pieces of the answer, then the finished answer.
 * Leave `conversationId` null to start a new conversation, and `documentIds` empty to
 * search every document. Throws an Error with a
 * message for the user if anything goes wrong, or an AbortError if `signal` stops it.
 */
export async function* ask(
  question: string,
  conversationId: string | null,
  documentIds: string[],
  signal: AbortSignal,
): AsyncGenerator<AnswerEvent> {
  let response: Response;
  try {
    response = await fetch("/api/ask", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        question,
        conversation_id: conversationId,
        document_ids: documentIds.length > 0 ? documentIds : null,
      }),
      signal,
    });
  } catch (error) {
    if (signal.aborted) throw error;
    throw new Error("Can't reach the app");
  }
  if (!response.ok || response.body === null) {
    throw await failure(response, "Couldn't ask this question");
  }

  const events = readEvents(response.body);
  while (true) {
    let next;
    try {
      next = await events.next();
    } catch (error) {
      if (signal.aborted) throw error;
      throw new Error("Lost the connection while answering. Try again.");
    }
    if (next.done) {
      throw new Error("The answer stopped before it was finished. Try again.");
    }
    const { event, data } = next.value;
    if (event === "saved") {
      const { conversation_id, message_id } = JSON.parse(data);
      yield {
        type: "saved",
        conversationId: conversation_id,
        messageId: message_id,
      };
    } else if (event === "status") {
      yield { type: "status", message: JSON.parse(data).message };
    } else if (event === "text") {
      yield { type: "text", text: JSON.parse(data).text };
    } else if (event === "done") {
      yield { type: "done", answer: JSON.parse(data) };
      return;
    } else if (event === "error") {
      throw new Error(JSON.parse(data).message);
    }
  }
}

/**
 * Where the passage is: "page 4", "pages 4–6", or its section in a file without pages.
 * Null when neither is known.
 */
export function placeLabel({
  page_start,
  page_end,
  headings,
}: Pick<Citation, "page_start" | "page_end" | "headings">): string | null {
  if (page_start === null) return headings.join(" > ") || null;
  return page_end === null || page_end === page_start
    ? `page ${page_start}`
    : `pages ${page_start}–${page_end}`;
}
