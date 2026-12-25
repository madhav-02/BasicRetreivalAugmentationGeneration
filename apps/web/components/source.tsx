"use client";

import { type ReactNode, useRef, useState } from "react";
import { mutedText, outlineButton } from "@/components/ui";
import { type Citation, placeLabel } from "@/lib/ask";
import { AnswerText } from "@/lib/markdown";

/** One source of an answer. Clicking it shows where the answer came from. */
export function Source({
  citation,
  messageId,
}: {
  citation: Citation;
  messageId: string | null;
}) {
  const dialog = useRef<HTMLDialogElement | null>(null);
  const [open, setOpen] = useState(false);

  const place = placeLabel(citation);
  const name = `[${citation.number}] ${citation.filename}${place === null ? "" : `, ${place}`}`;
  const { document_id, page_start } = citation;
  const chip = "block max-w-full truncate rounded-lg border border-line px-3 py-1.5";
  if (document_id === null) {
    return <span className={`${chip} text-muted`}>{name} (deleted)</span>;
  }
  if (messageId === null) return <span className={chip}>{name}</span>;

  const close = (
    <button
      type="button"
      onClick={() => dialog.current?.close()}
      className={outlineButton}
    >
      Close
    </button>
  );
  const fileUrl = `/api/documents/${document_id}/file`;

  return (
    <>
      <button
        type="button"
        onClick={() => {
          setOpen(true);
          dialog.current?.showModal();
        }}
        title={name}
        className={`${chip} text-left hover:bg-surface`}
      >
        {name}
      </button>
      <dialog
        ref={dialog}
        aria-label={citation.filename}
        onClose={() => setOpen(false)}
        className="m-auto max-h-[95dvh] w-full max-w-4xl rounded-lg bg-background p-4 text-foreground backdrop:bg-black/60"
      >
        {open &&
          (page_start === null ? (
            <Passage citation={citation} fileUrl={fileUrl} close={close} />
          ) : (
            <Pages
              citation={citation}
              firstPage={page_start}
              imageUrl={`/api/messages/${messageId}/citations/${citation.number}/pages`}
              fileUrl={fileUrl}
              close={close}
            />
          ))}
      </dialog>
    </>
  );
}

function OpenFile({ url, children }: { url: string; children: string }) {
  return (
    <a href={url} target="_blank" rel="noreferrer" className={outlineButton}>
      {children}
    </a>
  );
}

/** The passage itself, for a file without pages. */
function Passage({
  citation,
  fileUrl,
  close,
}: {
  citation: Citation;
  fileUrl: string;
  close: ReactNode;
}) {
  const section = placeLabel(citation);
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <p className="mr-auto min-w-0 font-medium wrap-anywhere">
          {citation.filename}
        </p>
        <OpenFile url={fileUrl}>Open file</OpenFile>
        {close}
      </div>
      {section !== null && (
        <p className={mutedText}>{section}</p>
      )}
      {/* Only a plain text file's passages aren't Markdown. */}
      {citation.filename.toLowerCase().endsWith(".txt") ? (
        <p className="wrap-anywhere whitespace-pre-wrap">{citation.text}</p>
      ) : (
        <AnswerText text={citation.text} />
      )}
    </div>
  );
}

/** Pages of a PDF, with the passage highlighted. */
function Pages({
  citation,
  firstPage,
  imageUrl,
  fileUrl,
  close,
}: {
  citation: Citation;
  firstPage: number;
  imageUrl: string;
  fileUrl: string;
  close: ReactNode;
}) {
  const [page, setPage] = useState(firstPage);
  const [state, setState] = useState<"loading" | "shown" | "failed">("loading");

  function turnTo(next: number) {
    setState("loading");
    setPage(next);
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <p className="mr-auto min-w-0 font-medium wrap-anywhere">
          {citation.filename}, page {page}
        </p>
        <button
          type="button"
          disabled={page === 1}
          onClick={() => turnTo(page - 1)}
          className={outlineButton}
        >
          Previous
        </button>
        <button
          type="button"
          disabled={state === "failed"}
          onClick={() => turnTo(page + 1)}
          className={outlineButton}
        >
          Next
        </button>
        <OpenFile url={`${fileUrl}#page=${page}`}>Open PDF</OpenFile>
        {close}
      </div>
      {state === "loading" && <p>Loading page…</p>}
      {state === "failed" ? (
        <p role="alert">There is no such page, or it can&apos;t be shown.</p>
      ) : (
        // eslint-disable-next-line @next/next/no-img-element -- drawn on request
        <img
          key={page}
          src={`${imageUrl}/${page}`}
          alt={`Page ${page} of ${citation.filename}`}
          onLoad={() => setState("shown")}
          onError={() => setState("failed")}
          className="w-full border border-line"
        />
      )}
    </div>
  );
}
