/** Reading and uploading documents from the browser, through this app's own server. */

import { failure } from "./errors.ts";

export type DocumentStatus = "queued" | "processing" | "ready" | "failed";

export type Document = {
  id: string;
  filename: string;
  kind: "pdf" | "docx" | "md" | "txt";
  size_bytes: number;
  status: DocumentStatus;
  error: string | null;
  page_count: number | null;
  created_at: string;
};

async function request(
  init: RequestInit,
  fallback: string,
  path = "",
): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(`/api/documents${path}`, init);
  } catch {
    throw new Error("Can't reach the app");
  }
  if (!response.ok) throw await failure(response, fallback);
  return response;
}

export async function listDocuments(): Promise<Document[]> {
  const response = await request({}, "Couldn't load your documents");
  return response.json();
}

/** The original file. Browsers show it, except a Word file, which they download. */
export function fileUrl(id: string): string {
  return `/api/documents/${encodeURIComponent(id)}/file`;
}

/** What a text or Markdown file says. */
export async function readText(id: string, signal: AbortSignal): Promise<string> {
  const path = `/${encodeURIComponent(id)}/file`;
  const response = await request({ signal }, "Couldn't open this document", path);
  return response.text();
}

export async function uploadDocument(file: File): Promise<void> {
  const body = new FormData();
  body.append("file", file);
  await request({ method: "POST", body }, "Couldn't upload this file");
}

export async function deleteDocument(id: string): Promise<void> {
  const path = `/${encodeURIComponent(id)}`;
  await request(
    { method: "DELETE", keepalive: true }, // finishes even if the page is closed
    "Couldn't delete this document",
    path,
  );
}

/** Indexes a document that failed again. */
export async function retryDocument(id: string): Promise<void> {
  const path = `/${encodeURIComponent(id)}/retry`;
  await request({ method: "POST" }, "Couldn't try this document again", path);
}

export function isIndexing(document: Document): boolean {
  return document.status === "queued" || document.status === "processing";
}

/** How many files are read before this one. They are read one at a time, oldest first. */
export function filesAhead(document: Document, all: Document[]): number {
  return all.filter(
    (other) =>
      other.status === "processing" ||
      (other.status === "queued" && other.created_at < document.created_at),
  ).length;
}

export function formatSize(bytes: number): string {
  const megabytes = bytes / (1024 * 1024);
  return megabytes >= 1
    ? `${megabytes.toFixed(1)} MB`
    : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}
