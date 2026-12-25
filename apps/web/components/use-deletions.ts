"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { deleteDocument, type Document } from "@/lib/documents";
import { messageOf } from "@/lib/errors";

const UNDO_MS = 10_000;

/**
 * Deletes documents a little later than asked, so it can be undone until then. They are
 * hidden at once. Leaving the page deletes them right away.
 */
export function useDeletions() {
  const [hidden, setHidden] = useState<string[]>([]);
  const [undoable, setUndoable] = useState<Document[]>([]);
  const [error, setError] = useState<string | null>(null);
  const timers = useRef(new Map<string, ReturnType<typeof setTimeout>>());

  const unhide = useCallback(
    (id: string) => setHidden((ids) => ids.filter((other) => other !== id)),
    [],
  );

  const finish = useCallback(
    async (id: string) => {
      clearTimeout(timers.current.get(id));
      timers.current.delete(id);
      setUndoable((all) => all.filter((d) => d.id !== id));
      try {
        await deleteDocument(id);
      } catch (reason) {
        unhide(id);
        setError(messageOf(reason));
      }
    },
    [unhide],
  );

  useEffect(() => {
    const waiting = timers.current;
    const finishAll = () => {
      for (const id of [...waiting.keys()]) void finish(id);
    };
    window.addEventListener("pagehide", finishAll);
    return () => {
      window.removeEventListener("pagehide", finishAll);
      finishAll();
    };
  }, [finish]);

  function remove(document: Document) {
    setError(null);
    setHidden((ids) => [...ids, document.id]);
    setUndoable((all) => [...all, document]);
    timers.current.set(
      document.id,
      setTimeout(() => finish(document.id), UNDO_MS),
    );
  }

  function undo({ id }: Document) {
    clearTimeout(timers.current.get(id));
    timers.current.delete(id);
    setUndoable((all) => all.filter((d) => d.id !== id));
    unhide(id);
  }

  return { hidden, undoable, error, remove, undo };
}
