"use client";

import { type DragEvent, useState } from "react";
import { DocumentPanel } from "@/components/document-panel";
import { Icon } from "@/components/icons";
import { useSidePanel } from "@/components/side-panel";
import {
  dangerText,
  ErrorText,
  mutedText,
  smallButton,
} from "@/components/ui";
import type { Upload } from "@/components/use-uploads";
import {
  type Document,
  filesAhead,
  formatSize,
  retryDocument,
} from "@/lib/documents";
import { messageOf } from "@/lib/errors";

const ACCEPTED = ".pdf,.docx,.md,.markdown,.txt";

/** Takes files that are chosen or dropped. */
function DropZone({ onFiles }: { onFiles: (files: File[]) => void }) {
  const [over, setOver] = useState(false);

  function drop(event: DragEvent) {
    event.preventDefault();
    setOver(false);
    onFiles([...event.dataTransfer.files]);
  }

  return (
    <label
      onDragOver={(event) => {
        event.preventDefault(); // or the browser opens the file instead
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={drop}
      className={`flex cursor-pointer flex-col items-center gap-1 rounded-xl border border-dashed p-6 text-center focus-within:border-accent hover:bg-surface ${over ? "border-accent bg-accent-soft" : "border-muted"}`}
    >
      <Icon name="upload" size={22} />
      <span className="font-medium">Drop files here, or choose files</span>
      <span className={`text-sm ${mutedText}`}>
        PDF, Word, Markdown or text
      </span>
      <input
        type="file"
        multiple
        accept={ACCEPTED}
        className="sr-only"
        onChange={(event) => {
          onFiles([...(event.currentTarget.files ?? [])]);
          event.currentTarget.value = ""; // so the same file can be chosen again
        }}
      />
    </label>
  );
}

function UploadRow({
  upload: { name, error, started },
  onDismiss,
}: {
  upload: Upload;
  onDismiss: () => void;
}) {
  return (
    <li className="flex items-center gap-3 py-3">
      <Icon name="upload" />
      <div className="min-w-0 flex-1">
        <p className="truncate font-medium" title={name}>
          {name}
        </p>
        {error !== null && <ErrorText>{error}</ErrorText>}
      </div>
      {error === null ? (
        <Badge look="bg-accent-soft text-accent">
          {started ? "Uploading…" : "Waiting to upload"}
        </Badge>
      ) : (
        <button type="button" onClick={onDismiss} className={smallButton}>
          Dismiss
        </button>
      )}
    </li>
  );
}

function Badge({ look, children }: { look: string; children: string }) {
  return (
    <span className={`shrink-0 rounded-md px-2 py-0.5 text-sm ${look}`}>
      {children}
    </span>
  );
}

function Status({ document, ahead }: { document: Document; ahead: number }) {
  switch (document.status) {
    case "ready":
      return <Badge look="text-success">Ready</Badge>;
    case "failed":
      return <Badge look="text-danger">Failed</Badge>;
    case "processing":
      return <Badge look="bg-accent-soft text-accent">Reading…</Badge>;
    case "queued":
      return (
        <Badge look="bg-surface text-muted">
          {ahead === 0
            ? "Next in line"
            : `Waiting, ${ahead} ${ahead === 1 ? "file" : "files"} ahead`}
        </Badge>
      );
  }
}

function DocumentRow({
  document,
  ahead,
  onOpen,
  onDelete,
  onChanged,
}: {
  document: Document;
  /** How many files are read before this one. */
  ahead: number;
  onOpen: () => void;
  onDelete: () => void;
  onChanged: () => void;
}) {
  const [working, setWorking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const pages = document.page_count;

  async function retry() {
    setWorking(true);
    setError(null);
    try {
      await retryDocument(document.id);
      onChanged();
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setWorking(false);
    }
  }

  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-1 py-3">
      <Icon name="file" />
      <div className="min-w-0 flex-1 basis-48">
        <button
          type="button"
          onClick={onOpen}
          title={document.filename}
          className="block max-w-full truncate text-left font-medium underline-offset-2 hover:underline"
        >
          {document.filename}
        </button>
        <p className={`text-sm ${mutedText}`}>
          {formatSize(document.size_bytes)}
          {pages !== null && ` · ${pages} ${pages === 1 ? "page" : "pages"}`}
        </p>
        {document.error && (
          <p className={`text-sm ${dangerText}`}>{document.error}</p>
        )}
        {error && <ErrorText>{error}</ErrorText>}
      </div>
      <Status document={document} ahead={ahead} />
      {document.status === "failed" && (
        <button
          type="button"
          disabled={working}
          onClick={retry}
          className={smallButton}
        >
          Try again
        </button>
      )}
      <button
        type="button"
        onClick={onDelete}
        aria-label={`Delete ${document.filename}`}
        title="Delete"
        className="rounded p-1 text-muted hover:bg-surface hover:text-foreground"
      >
        <Icon name="trash" />
      </button>
    </li>
  );
}

/** Everything about your files: adding, following along, reading and deleting. */
export function Documents({
  documents,
  error,
  uploads,
  onFiles,
  onDismiss,
  onDelete,
  onChanged,
}: {
  documents: Document[] | null;
  error: string | null;
  uploads: Upload[];
  onFiles: (files: File[]) => void;
  onDismiss: (key: number) => void;
  onDelete: (document: Document) => void;
  onChanged: () => void;
}) {
  const [filter, setFilter] = useState("");
  const panel = useSidePanel<string>();
  // Not one that was deleted meanwhile.
  const opened = documents?.find((d) => d.id === panel.shown);
  const wanted = filter.trim().toLowerCase();
  const shown = documents?.filter((d) => d.filename.toLowerCase().includes(wanted));

  return (
    <>
      <div className="min-w-0 flex-1 overflow-y-auto">
        <section aria-labelledby="documents" className="mx-auto flex w-full max-w-3xl flex-col gap-4 px-5 py-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 id="documents" className="text-xl font-semibold">
              Documents
            </h2>
            <input
              type="search"
              aria-label="Search by name"
              placeholder="Search by name"
              value={filter}
              onChange={(event) => setFilter(event.target.value)}
              className="rounded-md border border-line bg-transparent px-3 py-1.5 text-sm"
            />
          </div>
          <DropZone onFiles={onFiles} />
          {error && <ErrorText>{error}. Trying again…</ErrorText>}
          {uploads.length > 0 && (
            <ul aria-label="Uploads" className="divide-y divide-line">
              {uploads.map((upload) => (
                <UploadRow
                  key={upload.key}
                  upload={upload}
                  onDismiss={() => onDismiss(upload.key)}
                />
              ))}
            </ul>
          )}
          {documents === null || shown === undefined ? (
            !error && <p className={`text-sm ${mutedText}`}>Loading…</p>
          ) : shown.length === 0 ? (
            <p className={`text-sm ${mutedText}`}>
              {documents.length === 0
                ? "No documents yet."
                : "No document has that in its name."}
            </p>
          ) : (
            <ul className="divide-y divide-line">
              {shown.map((document) => (
                <DocumentRow
                  key={document.id}
                  document={document}
                  ahead={filesAhead(document, documents)}
                  onOpen={() => panel.open(document.id)}
                  onDelete={() => {
                    if (document.id === panel.shown) panel.close();
                    onDelete(document);
                  }}
                  onChanged={onChanged}
                />
              ))}
            </ul>
          )}
        </section>
      </div>
      {opened !== undefined && (
        <DocumentPanel
          document={opened}
          closing={panel.closing}
          onClose={panel.close}
        />
      )}
    </>
  );
}
