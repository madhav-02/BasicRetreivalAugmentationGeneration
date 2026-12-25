import { ErrorText } from "@/components/ui";
import type { Document } from "@/lib/documents";

/** The documents just deleted, for as long as that can be undone. */
export function UndoList({
  documents,
  error,
  onUndo,
}: {
  documents: Document[];
  error: string | null;
  onUndo: (document: Document) => void;
}) {
  return (
    <div
      aria-live="polite"
      className="pointer-events-none absolute inset-x-0 bottom-4 z-30 flex flex-col items-center gap-2 px-4"
    >
      {documents.map((document) => (
        <div
          key={document.id}
          className="pointer-events-auto flex w-full max-w-md items-center gap-3 rounded-xl border border-line bg-background px-4 py-3 text-sm shadow-lg"
        >
          <div className="min-w-0 flex-1">
            <p className="truncate font-medium">{document.filename} deleted</p>
            <p className="text-muted">
              Answers that used it stay, but their sources won&apos;t open.
            </p>
          </div>
          <button
            type="button"
            onClick={() => onUndo(document)}
            className="shrink-0 rounded px-2 py-1 font-medium text-accent hover:bg-surface"
          >
            Undo
          </button>
        </div>
      ))}
      {error && (
        <div className="pointer-events-auto rounded-xl border border-line bg-background px-4 py-3 shadow-lg">
          <ErrorText>{error}</ErrorText>
        </div>
      )}
    </div>
  );
}
