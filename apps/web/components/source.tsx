"use client";

import { type ReactNode, useEffect, useRef, useState } from "react";
import { Icon } from "@/components/icons";
import { mutedText } from "@/components/ui";
import { type Citation, placeLabel } from "@/lib/ask";
import { AnswerText } from "@/lib/markdown";

const panelButton = "rounded-md p-1.5 hover:bg-line disabled:opacity-40";

/** How long the panel takes to slide in or out. The same as `duration-250` below. */
export const SLIDE_MS = 250;

/** A source that is open, and the answer it belongs to. */
export type OpenSource = { citation: Citation; messageId: string };

/** One source of an answer. Choosing it shows where the answer came from. */
export function SourceChip({
  citation,
  onOpen,
}: {
  citation: Citation;
  /** Null while the answer isn't saved yet. */
  onOpen: ((citation: Citation) => void) | null;
}) {
  const place = placeLabel(citation);
  const name = `[${citation.number}] ${citation.filename}${place === null ? "" : `, ${place}`}`;
  const chip = "block max-w-full truncate rounded-lg border border-line px-3 py-1.5";
  if (citation.document_id === null) {
    return <span className={`${chip} text-muted`}>{name} (deleted)</span>;
  }
  if (onOpen === null) return <span className={chip}>{name}</span>;
  return (
    <button
      type="button"
      onClick={() => onOpen(citation)}
      title={name}
      className={`${chip} text-left hover:bg-surface`}
    >
      {name}
    </button>
  );
}

/** Where an answer came from: beside the chat, or over it on a small screen. */
export function SourcePanel({
  source: { citation, messageId },
  closing,
  onClose,
}: {
  source: OpenSource;
  /** It is sliding out, and removed after that. */
  closing: boolean;
  onClose: () => void;
}) {
  const panel = useRef<HTMLElement | null>(null);
  // So the keyboard and screen readers continue here, and go back afterwards.
  useEffect(() => {
    const before = document.activeElement;
    // Scrolling to it would skip the slide.
    panel.current?.focus({ preventScroll: true });
    return () => {
      if (before instanceof HTMLElement) before.focus();
    };
  }, []);

  const { document_id, page_start, number } = citation;
  const fileUrl = `/api/documents/${document_id}/file`;
  const close = (
    <button
      type="button"
      aria-label="Close source"
      onClick={onClose}
      className={panelButton}
    >
      <Icon name="close" />
    </button>
  );
  return (
    <aside
      ref={panel}
      tabIndex={-1}
      inert={closing}
      aria-label={`Source: ${citation.filename}`}
      onKeyDown={(event) => {
        if (event.key === "Escape") onClose();
      }}
      // Beside the chat, a negative margin as wide as the panel puts it just out of view, so
      // the chat grows as it leaves. On a small screen it slides over the chat.
      className={`fixed inset-0 z-20 overflow-y-auto bg-surface p-4 outline-none transition-[translate,margin] duration-250 ease-out motion-reduce:transition-none lg:static lg:w-[min(50%,48rem)] lg:shrink-0 lg:border-l lg:border-line starting:max-lg:translate-x-full starting:lg:-mr-[min(50%,48rem)] ${closing ? "max-lg:translate-x-full lg:-mr-[min(50%,48rem)]" : ""}`}
    >
      {page_start === null ? (
        <Passage citation={citation} fileUrl={fileUrl} close={close} />
      ) : (
        <Pages
          key={`${messageId}-${number}`}
          citation={citation}
          firstPage={page_start}
          imageUrl={`/api/messages/${messageId}/citations/${number}/pages`}
          fileUrl={fileUrl}
          close={close}
        />
      )}
    </aside>
  );
}

function OpenFile({ url, children }: { url: string; children: string }) {
  return (
    <a
      href={url}
      target="_blank"
      rel="noreferrer"
      aria-label={children}
      title={children}
      className={panelButton}
    >
      <Icon name="external" />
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
      <div className="flex items-center gap-1">
        <p className="min-w-0 flex-1 font-medium wrap-anywhere">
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
      <div className="flex items-center gap-1">
        <p className="min-w-0 flex-1 font-medium wrap-anywhere">
          {citation.filename}, page {page}
        </p>
        <button
          type="button"
          aria-label="Previous page"
          disabled={page === 1}
          onClick={() => turnTo(page - 1)}
          className={panelButton}
        >
          <Icon name="chevronLeft" />
        </button>
        <button
          type="button"
          aria-label="Next page"
          disabled={state === "failed"}
          onClick={() => turnTo(page + 1)}
          className={panelButton}
        >
          <Icon name="chevronRight" />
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
