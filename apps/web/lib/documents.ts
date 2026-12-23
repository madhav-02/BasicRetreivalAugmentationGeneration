/** Reading and uploading documents from the browser, through this app's own server. */

export type DocumentStatus = "queued" | "processing" | "ready" | "failed";

export type Document = {
  id: string;
  filename: string;
  size_bytes: number;
  status: DocumentStatus;
  error: string | null;
  page_count: number | null;
};

/** A message written for the user, whether or not the API sent one. */
async function failure(response: Response, fallback: string): Promise<Error> {
  const body: unknown = await response.json().catch(() => null);
  const detail =
    typeof body === "object" && body !== null && "detail" in body
      ? body.detail
      : null;
  return new Error(typeof detail === "string" ? detail : fallback);
}

async function request(init: RequestInit, fallback: string): Promise<Response> {
  let response: Response;
  try {
    response = await fetch("/api/documents", init);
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

export async function uploadDocument(file: File): Promise<void> {
  const body = new FormData();
  body.append("file", file);
  await request({ method: "POST", body }, "Couldn't upload this file");
}

export function isIndexing(document: Document): boolean {
  return document.status === "queued" || document.status === "processing";
}

export function formatSize(bytes: number): string {
  const megabytes = bytes / (1024 * 1024);
  return megabytes >= 1
    ? `${megabytes.toFixed(1)} MB`
    : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}
