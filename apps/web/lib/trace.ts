/** Explains how an answer was made, from the record the API keeps of it. */

export type Place = { place: number; score: number };

export type Candidate = {
  chunk_id: string;
  filename: string;
  page_start: number | null;
  page_end: number | null;
  meaning: Place | null;
  keywords: Place | null;
  merged: Place | null;
  reranked: Place | null;
  /** Its number among the passages the model read, or null if it wasn't given this one. */
  passage: number | null;
  /** Its number in the answer, or null if it wasn't cited. */
  citation: number | null;
  headings: string[];
  /** Null once the document is deleted or indexed again. */
  text: string | null;
};

export type Trace = {
  conversation_id: string;
  question: string;
  answer: string | null;
  found: boolean | null;
  helpful: boolean | null;
  feedback_note: string | null;
  asked_at: string;
  outcome: "answered" | "failed" | "stopped";
  error: string | null;
  searched_question: string | null;
  documents: string[] | null;
  candidates: Candidate[];
  removed_citations: number[];
  rerank_error: string | null;
  timings_ms: Record<string, number>;
  tokens: Record<string, number>;
  cost_usd: number | null;
  versions: Record<string, unknown>;
};

const count = (n: number, thing: string) => `${n} ${thing}${n === 1 ? "" : "s"}`;

/** What happened, in the order it happened, with anything unusual pointed out. */
export function story(trace: Trace): string[] {
  const { candidates, documents, removed_citations: removed } = trace;
  const read = candidates.filter((c) => c.passage !== null).length;
  const cited = candidates.filter((c) => c.citation !== null).length;
  const lines: string[] = [];

  if (trace.searched_question !== null && trace.searched_question !== trace.question) {
    lines.push(`It was a follow-up, so it was searched for as: “${trace.searched_question}”`);
  }
  if (documents !== null) {
    lines.push(
      documents.length > 0
        ? `Only these documents were searched: ${documents.join(", ")}.`
        : "Only chosen documents were searched, and they have been deleted since.",
    );
  }
  if (candidates.length > 0) {
    lines.push(
      `Searching found ${count(candidates.length, "passage")}. The model was given ${read === candidates.length ? "all of them" : `the best ${read}`}.`,
    );
  } else if ("search" in trace.timings_ms) {
    lines.push("Searching found no passages, so the model wasn't asked.");
  }
  if (trace.rerank_error !== null) {
    lines.push(
      `The second sorting of the passages failed, so they may be in a worse order than usual. ${trace.rerank_error.replace(/\.$/, "")}.`,
    );
  }
  if (trace.outcome === "failed") {
    lines.push(`It then failed: ${trace.error ?? "unknown error"}`);
  } else if (trace.outcome === "stopped") {
    lines.push("It was stopped before the answer was finished.");
  } else if (trace.found === false) {
    if (candidates.length > 0) {
      lines.push("The model said that the answer isn't in the passages it was given.");
    }
  } else {
    lines.push(
      cited > 0
        ? `The answer cites ${count(cited, "passage")}.`
        : "The answer cites nothing, so be careful with it.",
    );
  }
  if (removed.length > 0) {
    lines.push(
      `The model cited ${removed.length === 1 ? "a passage that doesn't" : "passages that don't"} exist (${removed.join(", ")}). That was taken out of the answer.`,
    );
  }
  return lines;
}

const STEPS: [key: string, label: string][] = [
  ["rewrite", "Rewriting the follow-up"],
  ["embed", "Preparing the question for search"],
  ["search", "Searching"],
  ["rerank", "Sorting the best passages again"],
  ["answer", "Writing the answer"],
];

/** The steps that were taken and how long each took, in order, with the total last. */
export function steps(timings: Record<string, number>): { label: string; time: string }[] {
  return [...STEPS, ["total", "Total"] as const].flatMap(([key, label]) => {
    const ms = timings[key];
    return ms === undefined ? [] : [{ label, time: duration(ms) }];
  });
}

export function duration(ms: number): string {
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

export function price(dollars: number | null): string {
  if (dollars === null) return "unknown";
  if (dollars === 0) return "$0";
  return dollars < 0.0001 ? "less than $0.0001" : `$${dollars.toFixed(4)}`;
}

/** The passages the model read, in its order, then the rest, those nearest to being read first. */
export function sorted(candidates: Candidate[]): { read: Candidate[]; unread: Candidate[] } {
  const last = Number.POSITIVE_INFINITY;
  const best = (c: Candidate) =>
    Math.min(c.meaning?.place ?? last, c.keywords?.place ?? last);
  // Subtracting two infinities isn't a number, so equal places are compared first.
  const by = (a: number, b: number) => (a === b ? 0 : a - b);
  return {
    read: candidates
      .filter((c) => c.passage !== null)
      .sort((a, b) => (a.passage ?? 0) - (b.passage ?? 0)),
    unread: candidates
      .filter((c) => c.passage === null)
      .sort(
        (a, b) =>
          by(a.reranked?.place ?? last, b.reranked?.place ?? last) ||
          by(a.merged?.place ?? last, b.merged?.place ?? last) ||
          by(best(a), best(b)),
      ),
  };
}

/** Where a passage came in each list it was in, like "by meaning #3 · merged #5". */
export function places(c: Candidate): string {
  const lists: [string, Place | null][] = [
    ["by meaning", c.meaning],
    ["by words", c.keywords],
    ["merged", c.merged],
    ["sorted again", c.reranked],
  ];
  return lists
    .filter(([, place]) => place !== null)
    .map(([name, place]) => `${name} #${place?.place}`)
    .join(" · ");
}
