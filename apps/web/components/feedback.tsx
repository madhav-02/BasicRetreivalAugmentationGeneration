"use client";

import { type FormEvent, useState } from "react";
import { giveFeedback } from "@/lib/conversations";
import { messageOf } from "@/lib/errors";

const MAX_NOTE_LENGTH = 2000; // the API's limit

/** Thumbs up or down on one answer. Clicking the same one again takes it back. */
export function Feedback({
  messageId,
  initialHelpful,
  initialNote,
}: {
  messageId: string;
  initialHelpful: boolean | null;
  initialNote: string;
}) {
  const [helpful, setHelpful] = useState(initialHelpful);
  const [note, setNote] = useState(initialNote);
  const [savedNote, setSavedNote] = useState(initialNote);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save(verdict: boolean | null, text: string) {
    setSaving(true);
    setError(null);
    try {
      await giveFeedback(messageId, verdict, text);
      setHelpful(verdict);
      setNote(text);
      setSavedNote(text);
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setSaving(false);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    save(helpful, note.trim());
  }

  const thumb = (value: boolean, label: string, icon: string) => (
    <button
      type="button"
      aria-label={label}
      aria-pressed={helpful === value}
      disabled={saving}
      onClick={() =>
        helpful === value ? save(null, "") : save(value, note.trim())
      }
      className={`rounded px-1.5 py-0.5 hover:bg-neutral-200 dark:hover:bg-neutral-800 ${helpful === value ? "bg-neutral-200 dark:bg-neutral-800" : "opacity-60"}`}
    >
      {icon}
    </button>
  );

  return (
    <div className="flex flex-col gap-2 text-sm">
      <div className="flex gap-1">
        {thumb(true, "Good answer", "👍")}
        {thumb(false, "Bad answer", "👎")}
      </div>
      {helpful !== null && (
        <form onSubmit={submit} className="flex gap-2">
          <input
            aria-label="What was good or bad about it?"
            placeholder="Why? (optional)"
            maxLength={MAX_NOTE_LENGTH}
            value={note}
            onChange={(event) => setNote(event.target.value)}
            className="min-w-0 flex-1 rounded-md border border-neutral-300 bg-transparent px-2 py-1 dark:border-neutral-700"
          />
          <button
            type="submit"
            disabled={saving || note.trim() === savedNote}
            className="rounded-md border border-neutral-300 px-2 py-1 disabled:opacity-60 dark:border-neutral-700"
          >
            {note.trim() === savedNote && savedNote !== "" ? "Saved" : "Save"}
          </button>
        </form>
      )}
      {error && (
        <p role="alert" className="text-red-700 dark:text-red-400">
          {error}
        </p>
      )}
    </div>
  );
}
