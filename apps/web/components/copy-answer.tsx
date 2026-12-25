"use client";

import { useEffect, useState } from "react";
import { Icon } from "@/components/icons";
import { mutedText, smallButton } from "@/components/ui";
import { answerWithSources, type Citation } from "@/lib/ask";

const LABELS = { ready: "Copy", copied: "Copied", failed: "Couldn't copy" };

/** Copies an answer together with its sources. */
export function CopyAnswer({
  text,
  citations,
}: {
  text: string;
  citations: Citation[];
}) {
  const [state, setState] = useState<keyof typeof LABELS>("ready");

  useEffect(() => {
    if (state === "ready") return;
    const timer = setTimeout(() => setState("ready"), 2000);
    return () => clearTimeout(timer);
  }, [state]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(answerWithSources(text, citations));
      setState("copied");
    } catch {
      setState("failed"); // the browser didn't allow it
    }
  }

  return (
    <button
      type="button"
      onClick={copy}
      className={`flex items-center gap-1.5 ${smallButton} ${mutedText}`}
    >
      <Icon name={state === "copied" ? "check" : "copy"} size={16} />
      <span aria-live="polite">{LABELS[state]}</span>
    </button>
  );
}
