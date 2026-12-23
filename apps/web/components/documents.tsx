"use client";

import { type ChangeEvent, useEffect, useState } from "react";
import {
  type Document,
  type DocumentStatus,
  formatSize,
  isIndexing,
  listDocuments,
  uploadDocument,
} from "@/lib/documents";

const REFRESH_MS = 2000;

const STATUS: Record<DocumentStatus, { label: string; dot: string }> = {
  queued: { label: "Queued", dot: "bg-neutral-400" },
  processing: { label: "Processing", dot: "animate-pulse bg-amber-500" },
  ready: { label: "Ready", dot: "bg-green-600" },
  failed: { label: "Failed", dot: "bg-red-600" },
};

function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : "Something went wrong";
}

/** The documents, refreshed while any is being indexed or the last load failed. */
function useDocuments() {
  const [documents, setDocuments] = useState<Document[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | undefined;

    async function refresh() {
      let again = true;
      try {
        const latest = await listDocuments();
        if (stopped) return;
        setDocuments(latest);
        setError(null);
        again = latest.some(isIndexing);
      } catch (reason) {
        if (stopped) return;
        setError(messageOf(reason));
      }
      if (again) timer = setTimeout(refresh, REFRESH_MS);
    }

    refresh();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [version]);

  return { documents, error, reload: () => setVersion((v) => v + 1) };
}

function DocumentRow({ document }: { document: Document }) {
  const { label, dot } = STATUS[document.status];
  const pages = document.page_count;
  return (
    <li className="flex items-start justify-between gap-4 py-3">
      <div className="min-w-0">
        <p className="truncate font-medium" title={document.filename}>
          {document.filename}
        </p>
        <p className="text-sm text-neutral-600 dark:text-neutral-400">
          {formatSize(document.size_bytes)}
          {pages !== null && ` · ${pages} ${pages === 1 ? "page" : "pages"}`}
        </p>
        {document.error && (
          <p className="text-sm text-red-700 dark:text-red-400">
            {document.error}
          </p>
        )}
      </div>
      <p className="flex shrink-0 items-center gap-2 text-sm">
        <span aria-hidden className={`size-2.5 rounded-full ${dot}`} />
        {label}
      </p>
    </li>
  );
}

export function Documents() {
  const { documents, error, reload } = useDocuments();
  const [uploading, setUploading] = useState<string | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);

  async function upload(event: ChangeEvent<HTMLInputElement>) {
    const input = event.currentTarget;
    const file = input.files?.[0];
    if (!file) return;
    setUploading(file.name);
    setUploadError(null);
    try {
      await uploadDocument(file);
      reload();
    } catch (reason) {
      setUploadError(`${file.name}: ${messageOf(reason)}`);
    } finally {
      setUploading(null);
      input.value = ""; // so choosing the same file again still counts as a change
    }
  }

  return (
    <section aria-labelledby="documents" className="flex flex-col gap-3">
      <div className="flex items-center justify-between gap-4">
        <h2 id="documents" className="text-lg font-semibold">
          Documents
        </h2>
        <label className="relative cursor-pointer rounded-md bg-foreground px-3 py-1.5 text-sm font-medium text-background focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-blue-600 has-disabled:cursor-default has-disabled:opacity-60">
          {uploading === null ? "Upload PDF" : "Uploading…"}
          <input
            type="file"
            accept="application/pdf,.pdf"
            className="sr-only"
            disabled={uploading !== null}
            onChange={upload}
          />
        </label>
      </div>

      {uploadError && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-400">
          {uploadError}
        </p>
      )}
      {error && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-400">
          {error}. Trying again…
        </p>
      )}

      {documents === null ? (
        !error && <p className="text-sm text-neutral-500">Loading…</p>
      ) : documents.length === 0 ? (
        <p className="text-sm text-neutral-600 dark:text-neutral-400">
          No documents yet. Upload a PDF to get started.
        </p>
      ) : (
        <ul className="divide-y divide-neutral-200 dark:divide-neutral-800">
          {documents.map((document) => (
            <DocumentRow key={document.id} document={document} />
          ))}
        </ul>
      )}
    </section>
  );
}
