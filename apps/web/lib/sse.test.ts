import assert from "node:assert/strict";
import { test } from "node:test";
import { readEvents, type ServerEvent } from "./sse.ts";

function streamOf(chunks: Uint8Array[], onCancel?: () => void) {
  return new ReadableStream<Uint8Array>({
    pull(controller) {
      const chunk = chunks.shift();
      if (chunk) controller.enqueue(chunk);
      else controller.close();
    },
    cancel: onCancel,
  });
}

const encode = (text: string) => new TextEncoder().encode(text);

async function collect(chunks: Uint8Array[]) {
  const events: ServerEvent[] = [];
  for await (const event of readEvents(streamOf(chunks))) events.push(event);
  return events;
}

const TWO = 'event: text\ndata: {"text":"café – 1"}\n\nevent: done\ndata: {}\n\n';
const EXPECTED = [
  { event: "text", data: '{"text":"café – 1"}' },
  { event: "done", data: "{}" },
];

test("reads several events from one chunk", async () => {
  assert.deepEqual(await collect([encode(TWO)]), EXPECTED);
});

test("reads events split at every possible byte", async () => {
  const bytes = encode(TWO);
  for (let i = 1; i < bytes.length; i++) {
    assert.deepEqual(await collect([bytes.slice(0, i), bytes.slice(i)]), EXPECTED);
  }
});

test("accepts Windows line endings", async () => {
  assert.deepEqual(await collect([encode(TWO.replaceAll("\n", "\r\n"))]), EXPECTED);
});

test("skips comments and joins data lines", async () => {
  assert.deepEqual(await collect([encode(": ping\n\ndata: a\ndata: b\n\n")]), [
    { event: "message", data: "a\nb" },
  ]);
});

test("drops an event cut off before its blank line", async () => {
  assert.deepEqual(await collect([encode("event: done\ndata: {}\n")]), []);
});

test("stopping early cancels the stream", async () => {
  let cancelled = false;
  const stream = streamOf([encode(TWO), encode(TWO)], () => (cancelled = true));
  for await (const event of readEvents(stream)) {
    assert.equal(event.event, "text");
    break;
  }
  assert.equal(cancelled, true);
});
