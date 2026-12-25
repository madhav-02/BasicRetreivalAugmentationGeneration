"use client";

import { useEffect, useRef, useState } from "react";
import { Icon } from "@/components/icons";
import type { Document } from "@/lib/documents";

/** Limits a chat to some documents. None chosen means all of them. */
export function DocumentPicker({
  documents,
  chosen,
  onChange,
}: {
  documents: Document[];
  chosen: string[];
  onChange: (chosen: string[]) => void;
}) {
  const [open, setOpen] = useState(false);
  const [filter, setFilter] = useState("");
  const picker = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    function closeOutside(event: PointerEvent) {
      if (!picker.current?.contains(event.target as Node)) setOpen(false);
    }
    document.addEventListener("pointerdown", closeOutside);
    return () => document.removeEventListener("pointerdown", closeOutside);
  }, [open]);

  const wanted = filter.trim().toLowerCase();
  const shown = documents.filter((d) => d.filename.toLowerCase().includes(wanted));
  const label =
    chosen.length === 0
      ? "All documents"
      : chosen.length === 1
        ? (documents.find((d) => d.id === chosen[0])?.filename ?? "1 document")
        : `${chosen.length} documents`;

  return (
    <div
      ref={picker}
      className="relative min-w-0"
      onKeyDown={(event) => {
        if (event.key === "Escape") setOpen(false);
      }}
    >
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((shown) => !shown)}
        className="flex max-w-full items-center gap-1.5 rounded-md px-2 py-1 text-sm text-muted hover:bg-surface"
      >
        <Icon name="file" size={16} />
        <span className="truncate">{label}</span>
      </button>
      {open && (
        <div
          role="group"
          aria-label="Documents to ask about"
          className="absolute bottom-full left-0 z-20 mb-2 flex max-h-80 w-80 max-w-[calc(100vw-3rem)] flex-col gap-2 rounded-xl border border-line bg-background p-3 text-sm shadow-lg"
        >
          <input
            autoFocus
            aria-label="Find a document"
            placeholder="Find a document"
            value={filter}
            onChange={(event) => setFilter(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") event.preventDefault(); // don't ask yet
            }}
            className="rounded-md border border-line bg-transparent px-2 py-1.5"
          />
          <ul className="flex min-h-0 flex-col overflow-y-auto">
            {shown.map(({ id, filename, status }) => (
              <li key={id}>
                <label
                  title={filename}
                  className={`flex items-center gap-2 rounded px-1 py-1.5 ${status === "ready" ? "hover:bg-surface" : "text-muted"}`}
                >
                  <input
                    type="checkbox"
                    checked={chosen.includes(id)}
                    disabled={status !== "ready"}
                    onChange={(event) =>
                      onChange(
                        event.target.checked
                          ? [...chosen, id]
                          : chosen.filter((other) => other !== id),
                      )
                    }
                  />
                  <span className="truncate">{filename}</span>
                  {status !== "ready" && (
                    <span className="ml-auto shrink-0">
                      {status === "failed" ? "failed" : "not ready yet"}
                    </span>
                  )}
                </label>
              </li>
            ))}
            {shown.length === 0 && (
              <li className="px-1 py-1.5 text-muted">Nothing by that name.</li>
            )}
          </ul>
          <button
            type="button"
            disabled={chosen.length === 0}
            onClick={() => onChange([])}
            className="self-start rounded px-1 underline underline-offset-2 disabled:text-muted disabled:no-underline"
          >
            {chosen.length === 0 ? "Asking about all documents" : "Ask about all"}
          </button>
        </div>
      )}
    </div>
  );
}
