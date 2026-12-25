"use client";

import { type ReactNode, useEffect, useState } from "react";
import { PdfPages } from "@/components/pdf-pages";
import { PanelHeader, SidePanel } from "@/components/side-panel";
import { ErrorText, mutedText } from "@/components/ui";
import { type Document, fileUrl, readText } from "@/lib/documents";
import { messageOf } from "@/lib/errors";
import { AnswerText } from "@/lib/markdown";

const MAX_CHARACTERS = 100_000; // more would make the page slow

/** One of your files, to read. */
export function DocumentPanel({
  document,
  closing,
  onClose,
}: {
  document: Document;
  closing: boolean;
  onClose: () => void;
}) {
  const { id, filename, kind } = document;
  const url = fileUrl(id);
  let content: ReactNode;
  if (kind === "pdf") {
    content = (
      <PdfPages
        key={id}
        filename={filename}
        firstPage={1}
        pageCount={document.page_count}
        imageUrl={`/api/documents/${encodeURIComponent(id)}/pages`}
        fileUrl={url}
        onClose={onClose}
      />
    );
  } else {
    content = (
      <div className="flex flex-col gap-3">
        <PanelHeader title={filename} fileUrl={url} onClose={onClose} />
        {kind === "docx" ? (
          <p className={mutedText}>
            Word files can&apos;t be shown here.{" "}
            <a href={url} className="underline underline-offset-2">
              Download it
            </a>{" "}
            to read it.
          </p>
        ) : (
          <FileText key={id} id={id} formatted={kind === "md"} />
        )}
      </div>
    );
  }
  return (
    <SidePanel label={`Document: ${filename}`} closing={closing} onClose={onClose}>
      {content}
    </SidePanel>
  );
}

function FileText({ id, formatted }: { id: string; formatted: boolean }) {
  const [text, setText] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    readText(id, controller.signal)
      .then(setText)
      .catch((reason) => {
        if (!controller.signal.aborted) setError(messageOf(reason));
      });
    return () => controller.abort();
  }, [id]);

  if (error !== null) return <ErrorText>{error}</ErrorText>;
  if (text === null) return <p>Loading…</p>;
  const start = text.slice(0, MAX_CHARACTERS);
  return (
    <>
      {formatted ? (
        <AnswerText text={start} />
      ) : (
        <p className="wrap-anywhere whitespace-pre-wrap">{start}</p>
      )}
      {start.length < text.length && (
        <p className={mutedText}>
          This is only the start. Open the file to read the rest.
        </p>
      )}
    </>
  );
}
