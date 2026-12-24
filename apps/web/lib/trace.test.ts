import assert from "node:assert/strict";
import { test } from "node:test";
import {
  type Candidate,
  duration,
  places,
  price,
  sorted,
  steps,
  story,
  type Trace,
} from "./trace.ts";

function candidate(change: Partial<Candidate>): Candidate {
  return {
    chunk_id: "c",
    filename: "handbook.pdf",
    page_start: 1,
    page_end: 1,
    meaning: null,
    keywords: null,
    merged: null,
    reranked: null,
    passage: null,
    citation: null,
    headings: [],
    text: "Taxis up to $45",
    ...change,
  };
}

function trace(change: Partial<Trace>): Trace {
  return {
    conversation_id: "c1",
    question: "Taxis?",
    answer: "Up to $45 [1].",
    found: true,
    helpful: null,
    feedback_note: null,
    asked_at: "2026-12-24T12:00:00Z",
    outcome: "answered",
    error: null,
    searched_question: "Taxis?",
    documents: null,
    candidates: [candidate({ passage: 1, citation: 1 }), candidate({})],
    removed_citations: [],
    rerank_error: null,
    timings_ms: { search: 50 },
    tokens: {},
    cost_usd: 0,
    versions: {},
    ...change,
  };
}

test("an ordinary answer has a short story", () => {
  assert.deepEqual(story(trace({})), [
    "Searching found 2 passages. The model was given the best 1.",
    "The answer cites 1 passage.",
  ]);
});

test("anything unusual is pointed out", () => {
  const text = story(
    trace({
      searched_question: "What can I claim for taxis?",
      documents: ["handbook.pdf"],
      rerank_error: "Voyage refused to rerank (HTTP 429)",
      removed_citations: [9],
    }),
  ).join("\n");
  assert.match(text, /searched for as: “What can I claim for taxis\?”/);
  assert.match(text, /Only these documents were searched: handbook\.pdf/);
  assert.match(text, /HTTP 429/);
  assert.match(text, /a passage that doesn't exist \(9\)/);
});

test("says why there is no answer", () => {
  const last = (change: Partial<Trace>) => story(trace(change)).at(-1);
  assert.match(last({ outcome: "failed", error: "Lost Ollama" }) ?? "", /failed: Lost Ollama/);
  assert.match(last({ outcome: "stopped" }) ?? "", /stopped/);
  assert.match(last({ found: false }) ?? "", /isn't in the passages/);
  assert.match(last({ found: false, candidates: [] }) ?? "", /found no passages/);
});

test("a question that failed before searching doesn't claim nothing was found", () => {
  const failed = trace({ outcome: "failed", error: "No key", candidates: [], timings_ms: {} });
  assert.deepEqual(story(failed), ["It then failed: No key"]);
});

test("only the steps that were taken are listed, total last", () => {
  assert.deepEqual(steps({ total: 1500, search: 57, first_text: 900 }), [
    { label: "Searching", time: "57 ms" },
    { label: "Total", time: "1.5 s" },
  ]);
  assert.equal(duration(999), "999 ms");
});

test("small prices stay readable", () => {
  assert.equal(price(0.00027752), "$0.0003");
  assert.equal(price(0.0000006), "less than $0.0001");
  assert.equal(price(0), "$0");
  assert.equal(price(null), "unknown");
});

test("passages the model read come first, then the ones that nearly were", () => {
  const at = (place: number) => ({ place, score: 0.5 });
  const { read, unread } = sorted([
    candidate({ chunk_id: "far", meaning: at(30) }),
    candidate({ chunk_id: "near", keywords: at(12) }),
    candidate({ chunk_id: "second", passage: 2 }),
    candidate({ chunk_id: "merged", merged: at(9), meaning: at(39) }),
    candidate({ chunk_id: "sorted", reranked: at(10), merged: at(15) }),
    candidate({ chunk_id: "first", passage: 1 }),
  ]);
  assert.deepEqual(read.map((c) => c.chunk_id), ["first", "second"]);
  assert.deepEqual(unread.map((c) => c.chunk_id), ["sorted", "merged", "near", "far"]);
});

test("shows only the lists a passage was in", () => {
  const c = candidate({ meaning: { place: 3, score: 0.6 }, merged: { place: 5, score: 0.1 } });
  assert.equal(places(c), "by meaning #3 · merged #5");
});
