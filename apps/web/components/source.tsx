"use client";

import { PdfPages } from "@/components/pdf-pages";
import { PanelHeader, SidePanel } from "@/components/side-panel";
import { mutedText } from "@/components/ui";
import { type Citation, placeLabel, sourceName } from "@/lib/ask";
import { fileUrl } from "@/lib/documents";
import { AnswerText } from "@/lib/markdown";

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
  const name = sourceName(citation);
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

/** Where an answer came from: a PDF's page with the passage highlighted, or the passage. */
export function SourcePanel({
  source: { citation, messageId },
  closing,
  onClose,
}: {
  source: OpenSource;
  closing: boolean;
  onClose: () => void;
}) {
  const { document_id, filename, page_start, number } = citation;
  if (document_id === null) return null; // deleted, so it can't be opened
  return (
    <SidePanel label={`Source: ${filename}`} closing={closing} onClose={onClose}>
      {page_start === null ? (
        <Passage
          citation={citation}
          fileUrl={fileUrl(document_id)}
          onClose={onClose}
        />
      ) : (
        <PdfPages
          key={`${messageId}-${number}`}
          filename={filename}
          firstPage={page_start}
          pageCount={null}
          imageUrl={`/api/messages/${messageId}/citations/${number}/pages`}
          fileUrl={fileUrl(document_id)}
          onClose={onClose}
        />
      )}
    </SidePanel>
  );
}

/** The passage itself, for a file without pages. */
function Passage({
  citation,
  fileUrl,
  onClose,
}: {
  citation: Citation;
  fileUrl: string;
  onClose: () => void;
}) {
  const section = placeLabel(citation);
  return (
    <div className="flex flex-col gap-3">
      <PanelHeader title={citation.filename} fileUrl={fileUrl} onClose={onClose} />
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
