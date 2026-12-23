/** Asking a question from the browser, and reading the answer as it is written. */

import { failure } from "./errors.ts";
import { readEvents } from "./sse.ts";

export type Citation = {
  number: number;
  chunk_id: string;
  document_id: string;
  filename: string;
  page_start: number | null;
  page_end: number | null;
};

export type Answer = {
  text: string;
  found: boolean;
  citations: Citation[];
};

export type AnswerEvent =
  | { type: "text"; text: string }
  /** The finished answer. Its text replaces the pieces shown so far. */
  | { type: "done"; answer: Answer };

/**
 * Yields the pieces of the answer, then the finished answer. Throws an Error with a
 * message for the user if anything goes wrong, or an AbortError if `signal` stops it.
 */
export async function* ask(
  question: string,
  signal: AbortSignal,
): AsyncGenerator<AnswerEvent> {
  let response: Response;
  try {
    response = await fetch("/api/ask", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ question }),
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
    if (event === "text") {
      yield { type: "text", text: JSON.parse(data).text };
    } else if (event === "done") {
      yield { type: "done", answer: JSON.parse(data) };
      return;
    } else if (event === "error") {
      throw new Error(JSON.parse(data).message);
    }
  }
}

/** "page 4", "pages 4–6", or null when the page isn't known. */
export function pageLabel({ page_start, page_end }: Citation): string | null {
  if (page_start === null) return null;
  return page_end === null || page_end === page_start
    ? `page ${page_start}`
    : `pages ${page_start}–${page_end}`;
}
