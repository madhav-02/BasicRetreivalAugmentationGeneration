"use client";

import { useRef, useState } from "react";
import { type Citation, pageLabel } from "@/lib/ask";

const button =
  "rounded-md border border-neutral-300 px-2 py-1 disabled:opacity-60 dark:border-neutral-700";

/** One source of an answer. Clicking it shows its page, with the passage highlighted. */
export function Source({
  citation,
  messageId,
}: {
  citation: Citation;
  messageId: string | null;
}) {
  const dialog = useRef<HTMLDialogElement | null>(null);
  const [page, setPage] = useState<number | null>(null); // null while closed
  const [state, setState] = useState<"loading" | "shown" | "failed">("loading");

  const pages = pageLabel(citation);
  const name = `[${citation.number}] ${citation.filename}${pages === null ? "" : `, ${pages}`}`;
  const { document_id, page_start } = citation;
  if (document_id === null) return <span>{name} (deleted)</span>;
  if (messageId === null || page_start === null) return <span>{name}</span>;

  function turnTo(next: number) {
    setState("loading");
    setPage(next);
  }

  return (
    <>
      <button
        type="button"
        onClick={() => {
          turnTo(page_start);
          dialog.current?.showModal();
        }}
        className="text-left wrap-anywhere underline decoration-neutral-400 underline-offset-2"
      >
        {name}
      </button>
      <dialog
        ref={dialog}
        aria-label={citation.filename}
        onClose={() => setPage(null)}
        className="m-auto max-h-[95dvh] w-full max-w-4xl rounded-lg bg-background p-4 text-foreground backdrop:bg-black/60"
      >
        {page !== null && (
          <div className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <p className="mr-auto min-w-0 font-medium wrap-anywhere">
                {citation.filename}, page {page}
              </p>
              <button
                type="button"
                disabled={page === 1}
                onClick={() => turnTo(page - 1)}
                className={button}
              >
                Previous
              </button>
              <button
                type="button"
                disabled={state === "failed"}
                onClick={() => turnTo(page + 1)}
                className={button}
              >
                Next
              </button>
              <a
                href={`/api/documents/${document_id}/file#page=${page}`}
                target="_blank"
                rel="noreferrer"
                className={button}
              >
                Open PDF
              </a>
              <button
                type="button"
                onClick={() => dialog.current?.close()}
                className={button}
              >
                Close
              </button>
            </div>
            {state === "loading" && <p>Loading page…</p>}
            {state === "failed" ? (
              <p role="alert">There is no such page, or it can&apos;t be shown.</p>
            ) : (
              // eslint-disable-next-line @next/next/no-img-element -- drawn on request
              <img
                key={page}
                src={`/api/messages/${messageId}/citations/${citation.number}/pages/${page}`}
                alt={`Page ${page} of ${citation.filename}`}
                onLoad={() => setState("shown")}
                onError={() => setState("failed")}
                className="w-full border border-neutral-300"
              />
            )}
          </div>
        )}
      </dialog>
    </>
  );
}
