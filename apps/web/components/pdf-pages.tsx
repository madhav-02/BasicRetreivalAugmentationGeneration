"use client";

import { useState } from "react";
import { Icon } from "@/components/icons";
import { PanelHeader, panelButton } from "@/components/side-panel";

/** The pages of a PDF in a side panel, one at a time. */
export function PdfPages({
  filename,
  firstPage,
  pageCount,
  imageUrl,
  fileUrl,
  onClose,
}: {
  filename: string;
  /** The page to start at. */
  firstPage: number;
  /** Null if it isn't known. */
  pageCount: number | null;
  /** Where the pictures are, without the page number. */
  imageUrl: string;
  fileUrl: string;
  onClose: () => void;
}) {
  const [page, setPage] = useState(firstPage);
  const [state, setState] = useState<"loading" | "shown" | "failed">("loading");

  function turnTo(next: number) {
    setState("loading");
    setPage(next);
  }

  const of = pageCount === null ? "" : ` of ${pageCount}`;
  return (
    <div className="flex flex-col gap-3">
      <PanelHeader
        title={`${filename}, page ${page}${of}`}
        fileUrl={`${fileUrl}#page=${page}`}
        onClose={onClose}
      >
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
          disabled={page === pageCount || state === "failed"}
          onClick={() => turnTo(page + 1)}
          className={panelButton}
        >
          <Icon name="chevronRight" />
        </button>
      </PanelHeader>
      {state === "loading" && <p>Loading page…</p>}
      {state === "failed" ? (
        <p role="alert">There is no such page, or it can&apos;t be shown.</p>
      ) : (
        // eslint-disable-next-line @next/next/no-img-element -- drawn on request
        <img
          key={page}
          src={`${imageUrl}/${page}`}
          alt={`Page ${page} of ${filename}`}
          onLoad={() => setState("shown")}
          onError={() => setState("failed")}
          className="w-full border border-line"
        />
      )}
    </div>
  );
}
