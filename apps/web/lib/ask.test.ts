import assert from "node:assert/strict";
import { afterEach, mock, test } from "node:test";
import {
  type AnswerEvent,
  answerWithSources,
  ask,
  type Citation,
  placeLabel,
} from "./ask.ts";

afterEach(() => mock.restoreAll());

function reply(body: BodyInit | null, status = 200) {
  return mock.method(globalThis, "fetch", async () => new Response(body, { status }));
}

async function collect(signal = new AbortController().signal) {
  const events: AnswerEvent[] = [];
  let error: Error | null = null;
  try {
    const options = { conversationId: "c1", documentIds: [], retryOf: "m0", signal };
    for await (const event of ask("Why?", options)) events.push(event);
  } catch (reason) {
    error = reason as Error;
  }
  return { events, error };
}

const SAVED =
  'event: saved\ndata: {"conversation_id":"c1","message_id":"m1"}\n\n';
const STATUS = 'event: status\ndata: {"message":"Waiting…"}\n\n';
const TEXT = 'event: text\ndata: {"text":"Because"}\n\n';
const ANSWER = { text: "Because [1].", found: true, citations: [] };

test("yields where it was saved, the pieces, then the finished answer", async () => {
  const fetched = reply(
    `${SAVED}${STATUS}${TEXT}event: done\ndata: ${JSON.stringify(ANSWER)}\n\n`,
  );
  const { events, error } = await collect();
  assert.equal(error, null);
  assert.deepEqual(events, [
    { type: "saved", conversationId: "c1", messageId: "m1" },
    { type: "status", message: "Waiting…" },
    { type: "text", text: "Because" },
    { type: "done", answer: ANSWER },
  ]);
  const [url, init] = fetched.mock.calls[0]?.arguments as unknown as [string, RequestInit];
  assert.equal(url, "/api/ask");
  assert.deepEqual(JSON.parse(init.body as string), {
    question: "Why?",
    conversation_id: "c1",
    retry_of: "m0",
    document_ids: null,
  });
});

test("throws the message of an error event, keeping earlier pieces", async () => {
  reply(`${TEXT}event: error\ndata: {"message":"Lost Ollama"}\n\n`);
  const { events, error } = await collect();
  assert.equal(events.length, 1);
  assert.equal(error?.message, "Lost Ollama");
});

test("notices a stream that ends without finishing", async () => {
  reply(TEXT);
  assert.match((await collect()).error?.message ?? "", /stopped before it was finished/);
});

test("explains a connection lost partway", async () => {
  let sent = false;
  reply(
    new ReadableStream({
      pull(controller) {
        if (sent) return controller.error(new TypeError("network error"));
        sent = true;
        controller.enqueue(new TextEncoder().encode(TEXT));
      },
    }),
  );
  const { events, error } = await collect();
  assert.equal(events.length, 1);
  assert.match(error?.message ?? "", /Lost the connection/);
});

test("uses the API's message for a refused request", async () => {
  reply('{"detail":"Can\'t reach the API"}', 502);
  assert.equal((await collect()).error?.message, "Can't reach the API");
});

test("has its own message when the API's isn't meant for people", async () => {
  reply('{"detail":[{"msg":"Value error"}]}', 422);
  assert.equal((await collect()).error?.message, "Couldn't ask this question");
});

test("passes on an abort unchanged, so it isn't shown as an error", async () => {
  mock.method(globalThis, "fetch", async (_url: string, init: RequestInit) => {
    init.signal?.throwIfAborted();
  });
  assert.equal((await collect(AbortSignal.abort())).error?.name, "AbortError");
});

test("labels where a passage is", () => {
  const pages = (page_start: number | null, page_end: number | null) =>
    placeLabel({ page_start, page_end, headings: ["Travel", "Taxis"] } as Citation);
  assert.equal(pages(4, 4), "page 4");
  assert.equal(pages(4, 6), "pages 4–6");
  assert.equal(pages(4, null), "page 4");
  assert.equal(pages(null, null), "Travel > Taxis");
  const nowhere = { page_start: null, page_end: null, headings: [] as string[] };
  assert.equal(placeLabel(nowhere as unknown as Citation), null);
});

test("copies an answer with its sources", () => {
  const source = { number: 1, filename: "rules.pdf", page_start: 4, page_end: 6 };
  assert.equal(
    answerWithSources("Up to $45 [1].", [source as Citation]),
    "Up to $45 [1].\n\nSources:\n[1] rules.pdf, pages 4–6",
  );
  assert.equal(answerWithSources("Hello.", []), "Hello.");
});
