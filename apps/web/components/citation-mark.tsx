"use client";

import { useId, useState } from "react";
import { type Citation, placeLabel } from "@/lib/ask";

const PREVIEW_WIDTH = 320;
const PREVIEW_HEIGHT = 170; // at most, to decide whether it fits below
const GAP = 6;

/** Where the preview goes: near the marker, without leaving the window. */
function besides(marker: DOMRect) {
  const left = Math.max(
    GAP,
    Math.min(marker.left, window.innerWidth - PREVIEW_WIDTH - GAP),
  );
  return marker.bottom + GAP + PREVIEW_HEIGHT < window.innerHeight
    ? { left, top: marker.bottom + GAP }
    : { left, bottom: window.innerHeight - marker.top + GAP };
}

/** A source's number inside an answer. Pointing at it previews what was cited. */
export function CitationMark({
  citation,
  onOpen,
}: {
  citation: Citation;
  /** Null while the answer isn't saved yet. */
  onOpen: ((citation: Citation) => void) | null;
}) {
  const id = useId();
  const [position, setPosition] = useState<ReturnType<typeof besides> | null>(
    null,
  );
  const { number, filename, text, document_id } = citation;
  const place = placeLabel(citation);
  const show = (target: Element) =>
    setPosition(besides(target.getBoundingClientRect()));
  const hide = () => setPosition(null);

  return (
    <>
      <button
        type="button"
        aria-label={`Source ${number}`}
        aria-describedby={position === null ? undefined : id}
        onMouseEnter={(event) => show(event.currentTarget)}
        onMouseLeave={hide}
        onFocus={(event) => show(event.currentTarget)}
        onBlur={hide}
        onClick={() => {
          hide();
          if (document_id !== null) onOpen?.(citation);
        }}
        className="mx-0.5 rounded bg-accent-soft px-1.5 align-baseline text-xs font-medium text-accent"
      >
        {number}
      </button>
      {position !== null && (
        <span
          id={id}
          role="tooltip"
          style={{ ...position, width: PREVIEW_WIDTH }}
          className="pointer-events-none fixed z-30 max-w-[calc(100vw-12px)] rounded-lg border border-line bg-background p-3 text-sm font-normal shadow-lg"
        >
          <span className="block truncate font-medium">{filename}</span>
          {place !== null && (
            <span className="block truncate text-muted">{place}</span>
          )}
          <span className="mt-1 line-clamp-4 text-muted">
            {document_id === null ? "This document was deleted." : text}
          </span>
        </span>
      )}
    </>
  );
}
