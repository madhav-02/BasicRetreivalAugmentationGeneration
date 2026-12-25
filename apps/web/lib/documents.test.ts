import assert from "node:assert/strict";
import { test } from "node:test";
import { type Document, type DocumentStatus, filesAhead } from "./documents.ts";

const made = (id: string, status: DocumentStatus, minute: number): Document => ({
  id,
  filename: `${id}.pdf`,
  kind: "pdf",
  size_bytes: 1,
  status,
  error: null,
  page_count: null,
  created_at: `2026-01-01T10:0${minute}:00Z`,
});

test("counts the files that are read first", () => {
  const first = made("first", "queued", 2);
  const last = made("last", "queued", 3);
  const all = [last, first, made("now", "processing", 1), made("old", "ready", 0)];
  assert.equal(filesAhead(first, all), 1);
  assert.equal(filesAhead(last, all), 2);
});
