import type { Metadata } from "next";
import Link from "next/link";
import { headers } from "next/headers";
import { type ReactNode, Suspense } from "react";
import { API_URL } from "@/lib/api";
import { placeLabel } from "@/lib/ask";
import { failure, messageOf } from "@/lib/errors";
import { loginCookie } from "@/lib/login";
import { AnswerText } from "@/lib/markdown";
import {
  type Candidate,
  places,
  price,
  sorted,
  steps,
  story,
  type Trace,
} from "@/lib/trace";
import { requireLogin } from "@/lib/user";

export const metadata: Metadata = { title: "How this was answered" };

const quiet = "text-sm text-muted";

async function readTrace(id: string): Promise<Trace> {
  const cookie = loginCookie((await headers()).get("cookie")) ?? "";
  let response: Response;
  try {
    response = await fetch(
      `${API_URL}/conversations/messages/${encodeURIComponent(id)}/trace`,
      { headers: { cookie }, cache: "no-store", signal: AbortSignal.timeout(10_000) },
    );
  } catch {
    throw new Error("Can't reach the API");
  }
  if (!response.ok) {
    throw await failure(response, "Couldn't read how this was answered");
  }
  return response.json();
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-3">
      <h2 className="text-lg font-semibold">{title}</h2>
      {children}
    </section>
  );
}

function Rows({ rows }: { rows: [label: string, value: string][] }) {
  return (
    <dl className="grid w-fit grid-cols-[auto_auto] gap-x-8 gap-y-1 text-sm">
      {rows.map(([label, value]) => (
        <div key={label} className="contents">
          <dt className="text-muted">{label}</dt>
          <dd className="wrap-anywhere tabular-nums">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function Passage({ candidate }: { candidate: Candidate }) {
  const { filename, headings, text, passage, citation } = candidate;
  const place = placeLabel(candidate);
  return (
    <li>
      <details className="rounded-md border border-line px-3 py-2 text-sm">
        <summary className="cursor-pointer wrap-anywhere">
          {passage !== null && `${passage}. `}
          {filename}
          {place !== null && `, ${place}`}
          {citation !== null && (
            <strong className="font-semibold"> (cited as [{citation}])</strong>
          )}
          <span className={`block ${quiet}`}>{places(candidate)}</span>
        </summary>
        <div className="mt-3 flex flex-col gap-2">
          {headings.length > 0 && <p className={quiet}>{headings.join(" > ")}</p>}
          <p className="wrap-anywhere whitespace-pre-wrap">
            {text ??
              "The text isn't available, because the document was deleted or read again since."}
          </p>
        </div>
      </details>
    </li>
  );
}

function Passages({ candidates }: { candidates: Candidate[] }) {
  const { read, unread } = sorted(candidates);
  if (candidates.length === 0) return null;
  return (
    <Section title="Passages">
      <p className={quiet}>
        Open the ones the model read and look for the right answer. If it is there, the
        model missed it. If it is only among the others, they were sorted badly. If it is
        in neither, searching missed it or your documents don&apos;t say.
      </p>
      {read.length > 0 && (
        <>
          <h3 className="font-medium">Read by the model ({read.length})</h3>
          <ol className="flex flex-col gap-2">
            {read.map((c) => (
              <Passage key={c.chunk_id} candidate={c} />
            ))}
          </ol>
        </>
      )}
      {unread.length > 0 && (
        <details>
          <summary className="cursor-pointer font-medium">
            Found, but not read ({unread.length})
          </summary>
          <ol className="mt-3 flex flex-col gap-2">
            {unread.map((c) => (
              <Passage key={c.chunk_id} candidate={c} />
            ))}
          </ol>
        </details>
      )}
      <p className={quiet}>
        The numbers show where a passage came in each list: found by meaning, found by
        words, both lists merged, then sorted again.
      </p>
    </Section>
  );
}

function Details({ trace }: { trace: Trace }) {
  const { tokens, versions } = trace;
  const settings = Object.entries(versions).flatMap(([name, value]): [string, string][] =>
    typeof value === "object" && value !== null
      ? Object.entries(value).map(([key, v]) => [`${name}: ${key}`, String(v)])
      : [[name, String(value)]],
  );
  return (
    <details>
      <summary className="cursor-pointer text-lg font-semibold">
        Models, settings and tokens
      </summary>
      <div className="mt-3">
        <Rows
          rows={[...settings, ...Object.entries(tokens).map(([name, n]): [string, string] => [
            `tokens: ${name}`,
            n.toLocaleString("en"),
          ])].map(([label, value]) => [label.replaceAll("_", " "), value])}
        />
      </div>
    </details>
  );
}

async function Explanation({ id }: { id: string }) {
  await requireLogin(`/answers/${encodeURIComponent(id)}`);
  let trace: Trace;
  try {
    trace = await readTrace(id);
  } catch (error) {
    return <p role="alert">{messageOf(error)}.</p>;
  }
  return (
    <>
      <article className="flex flex-col gap-3">
        <h2 className="font-semibold wrap-anywhere whitespace-pre-wrap">
          {trace.question}
        </h2>
        {trace.answer !== null && <AnswerText text={trace.answer} />}
        {trace.helpful !== null && (
          <p className={`wrap-anywhere ${quiet}`}>
            You gave this {trace.helpful ? "👍" : "👎"}
            {trace.feedback_note !== null && `: ${trace.feedback_note}`}
          </p>
        )}
        <Link href={`/?chat=${trace.conversation_id}`} className="self-start text-sm underline">
          Open the chat
        </Link>
      </article>
      <Section title="What happened">
        <ol className="flex list-decimal flex-col gap-1 pl-5">
          {story(trace).map((line) => (
            <li key={line} className="wrap-anywhere">
              {line}
            </li>
          ))}
        </ol>
      </Section>
      <Passages candidates={trace.candidates} />
      <Section title="Time and cost">
        <Rows
          rows={[
            ...steps(trace.timings_ms).map(({ label, time }): [string, string] => [label, time]),
            ["Cost, before any free allowance", price(trace.cost_usd)],
          ]}
        />
      </Section>
      <Details trace={trace} />
    </>
  );
}

export default function Page({ params }: PageProps<"/answers/[id]">) {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-8 px-6 py-8">
      <h1 className="text-2xl font-semibold tracking-tight">How this was answered</h1>
      <Suspense fallback={<p className={quiet}>Loading…</p>}>
        {params.then(({ id }) => (
          <Explanation id={id} />
        ))}
      </Suspense>
    </main>
  );
}
