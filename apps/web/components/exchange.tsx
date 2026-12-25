/** One question, with its answer, sources and feedback. */

import Link from "next/link";
import { Feedback } from "@/components/feedback";
import { Source } from "@/components/source";
import { ErrorText, mutedText } from "@/components/ui";
import type { Exchange } from "@/components/use-chat";
import type { Citation } from "@/lib/ask";
import { AnswerText } from "@/lib/markdown";

function Sources({
  citations,
  messageId,
}: {
  citations: Citation[];
  messageId: string | null;
}) {
  return (
    <div className="text-sm">
      <h3 className="font-medium">Sources</h3>
      <ol className={`mt-1 flex flex-col gap-1 ${mutedText}`}>
        {citations.map((citation) => (
          <li key={citation.number} className="wrap-anywhere">
            <Source citation={citation} messageId={messageId} />
          </li>
        ))}
      </ol>
    </div>
  );
}

export function ExchangeView({ exchange }: { exchange: Exchange }) {
  const { question, text, citations, state, error } = exchange;
  return (
    <article className="flex flex-col gap-3" aria-busy={state === "writing"}>
      <h2 className="font-semibold wrap-anywhere whitespace-pre-wrap">
        {question}
      </h2>
      <div aria-live="polite" className="flex flex-col gap-3">
        {text !== "" && <AnswerText text={text} />}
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
          <Sources citations={citations} messageId={exchange.messageId} />
        )}
      </div>
      {state === "done" && exchange.messageId !== null && (
        <Feedback
          messageId={exchange.messageId}
          initialHelpful={exchange.helpful}
          initialNote={exchange.note}
        />
      )}
      {state !== "writing" && exchange.messageId !== null && (
        <Link
          href={`/answers/${exchange.messageId}`}
          className={`self-start text-sm underline underline-offset-2 ${mutedText}`}
        >
          How was this answered?
        </Link>
      )}
    </article>
  );
}
