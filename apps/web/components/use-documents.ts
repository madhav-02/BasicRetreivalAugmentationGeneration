"use client";

import { useCallback, useEffect, useState } from "react";
import { type Document, isIndexing, listDocuments } from "@/lib/documents";
import { messageOf } from "@/lib/errors";

const REFRESH_MS = 2000;

/** The documents, refreshed while any is being indexed or the last load failed. */
export function useDocuments() {
  const [documents, setDocuments] = useState<Document[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | undefined;

    async function refresh() {
      let again = true;
      try {
        const latest = await listDocuments();
        if (stopped) return;
        setDocuments(latest);
        setError(null);
        again = latest.some(isIndexing);
      } catch (reason) {
        if (stopped) return;
        setError(messageOf(reason));
      }
      if (again) timer = setTimeout(refresh, REFRESH_MS);
    }

    refresh();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [version]);

  const reload = useCallback(() => setVersion((v) => v + 1), []);
  return { documents, error, reload };
}
