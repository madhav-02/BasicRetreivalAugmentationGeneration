"use client";

import { useCallback, useRef, useState } from "react";
import { uploadDocument } from "@/lib/documents";
import { messageOf } from "@/lib/errors";

export type Upload = {
  key: number;
  name: string;
  started: boolean;
  /** Why it failed. It stays in the list until dismissed. */
  error: string | null;
};

/** Uploads files one after another. `onUploaded` must stay the same between renders. */
export function useUploads(onUploaded: () => void) {
  const [uploads, setUploads] = useState<Upload[]>([]);
  const nextKey = useRef(0);
  const queue = useRef(Promise.resolve());

  const dismiss = useCallback(
    (key: number) => setUploads((all) => all.filter((u) => u.key !== key)),
    [],
  );

  const add = useCallback(
    (files: File[]) => {
      const update = (key: number, change: Partial<Upload>) =>
        setUploads((all) =>
          all.map((u) => (u.key === key ? { ...u, ...change } : u)),
        );

      for (const file of files) {
        const key = nextKey.current++;
        setUploads((all) => [
          ...all,
          { key, name: file.name, started: false, error: null },
        ]);
        queue.current = queue.current.then(async () => {
          update(key, { started: true });
          try {
            await uploadDocument(file);
            dismiss(key);
            onUploaded();
          } catch (reason) {
            update(key, { error: messageOf(reason) });
          }
        });
      }
    },
    [dismiss, onUploaded],
  );

  return { uploads, add, dismiss };
}
