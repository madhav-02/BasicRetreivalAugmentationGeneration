/** One question, with its answer, sources and feedback. */

import Link from "next/link";
import { memo, useCallback, useMemo } from "react";
import { Feedback } from "@/components/feedback";
import { CitationMark } from "@/components/citation-mark";
import { CopyAnswer } from "@/components/copy-answer";
import { type OpenSource, SourceChip } from "@/components/source";
import { ErrorText, mutedText } from "@/components/ui";
import type { Exchange } from "@/components/use-chat";
import type { Citation } from "@/lib/ask";
import { AnswerText } from "@/lib/markdown";

function Sources({
  citations,
  onOpen,
}: {
  citations: Citation[];
  onOpen: ((citation: Citation) => void) | null;
}) {
  return (
    <div className="flex flex-col gap-2 text-sm">
      <h3 className={mutedText}>Sources</h3>
      <ol className="flex flex-wrap gap-2">
        {citations.map((citation) => (
          <li key={citation.number} className="min-w-0 max-w-full">
            <SourceChip citation={citation} onOpen={onOpen} />
          </li>
        ))}
      </ol>
    </div>
  );
}

/** Remembered, so typing the next question doesn't draw every answer again. */
export const ExchangeView = memo(function ExchangeView({
  exchange,
  onOpenSource,
}: {
  exchange: Exchange;
  /** Must stay the same function between renders. */
  onOpenSource: (source: OpenSource) => void;
}) {
  const { question, text, citations, state, error, messageId } = exchange;
  const open = useMemo(
    () =>
      messageId === null
        ? null
        : (citation: Citation) => onOpenSource({ citation, messageId }),
    [messageId, onOpenSource],
  );
  const mark = useCallback(
    (number: number) => {
      const citation = citations.find((c) => c.number === number);
      // While the answer is being written, its sources aren't known yet.
      if (citation === undefined) return `[${number}]`;
      return <CitationMark citation={citation} onOpen={open} />;
    },
    [citations, open],
  );
  return (
    <article className="flex flex-col gap-3" aria-busy={state === "writing"}>
      <h2 className="max-w-[85%] self-end rounded-2xl bg-surface px-4 py-2 wrap-anywhere whitespace-pre-wrap">
        {question}
      </h2>
      <div aria-live="polite" className="flex flex-col gap-3">
        {text !== "" && <AnswerText text={text} citation={mark} />}
        {state === "writing" && text === "" && (
          <p className={`text-sm ${mutedText}`}>
            {exchange.status}
          </p>
        )}
        {state === "unfinished" && error === null && (
          <p className={`text-sm ${mutedText}`}>
            {text === "" ? "This wasn't answered." : "This answer isn't complete."}
          </p>
        )}
        {error && <ErrorText>{error}</ErrorText>}
        {citations.length > 0 && (
          <Sources citations={citations} onOpen={open} />
        )}
      </div>
      {state !== "writing" && exchange.messageId !== null && (
        <div className="flex flex-wrap items-start gap-x-4 gap-y-2 text-sm">
          {state === "done" && exchange.found !== false && (
            <CopyAnswer text={text} citations={citations} />
          )}
          {state === "done" && (
            <Feedback
              messageId={exchange.messageId}
              initialHelpful={exchange.helpful}
              initialNote={exchange.note}
            />
          )}
          <Link
            href={`/answers/${exchange.messageId}`}
            className={`py-0.5 underline underline-offset-2 ${mutedText}`}
          >
            How was this answered?
          </Link>
        </div>
      )}
    </article>
  );
});
