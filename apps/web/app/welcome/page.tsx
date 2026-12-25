import type { Metadata } from "next";
import Link from "next/link";
import { Icon, type IconName } from "@/components/icons";

export const metadata: Metadata = {
  title: "Ask your documents",
  description: "Ask questions about your files, and see the page every answer came from.",
};

const STEPS: { icon: IconName; title: string; text: string }[] = [
  { icon: "upload", title: "Upload", text: "Add your PDF, Word, Markdown or text files." },
  { icon: "chat", title: "Ask", text: "Use your own words, then ask follow-up questions." },
  { icon: "check", title: "Check", text: "Open the exact page an answer came from." },
];

/** A made-up question and answer, drawn the way the app shows them. */
function Example() {
  return (
    <figure className="flex flex-col gap-4 rounded-2xl border border-line p-5 sm:p-6">
      <figcaption className="sr-only">An example of a question and its answer</figcaption>
      <p className="ml-8 self-end rounded-2xl bg-surface px-4 py-2.5">
        How many days of annual leave do I get?
      </p>
      <p className="leading-relaxed">
        Full-time staff receive 25 days of annual leave a year. Up to 5 unused days can be carried
        over until 31 March.{" "}
        <span className="rounded bg-accent-soft px-1.5 text-xs font-medium text-accent">1</span>
      </p>
      <p className="flex items-center gap-2 self-start rounded-lg border border-line px-3 py-2 text-sm">
        <Icon name="file" size={16} />
        Staff handbook.pdf, page 1
      </p>
    </figure>
  );
}

/** What visitors see at the app's address until they log in (see proxy.ts). */
export default function Page() {
  return (
    <main className="mx-auto flex w-full max-w-5xl flex-1 flex-col justify-center gap-16 px-6 py-14">
      <section className="grid items-center gap-10 md:grid-cols-2 md:gap-14">
        <div className="flex flex-col items-start gap-5">
          <h1 className="text-4xl leading-tight font-semibold tracking-tight text-balance sm:text-5xl sm:leading-tight">
            Answers from your files, with the page to prove it
          </h1>
          <p className="text-lg text-muted">
            Stop searching through long documents. Ask a question, and check the source in one
            click.
          </p>
          <div className="flex flex-wrap gap-3">
            <Link
              href="/signup"
              className="rounded-lg bg-foreground px-5 py-2.5 font-medium text-background hover:opacity-90"
            >
              Create an account
            </Link>
            <Link
              href="/login"
              className="rounded-lg border border-line px-5 py-2.5 font-medium hover:bg-surface"
            >
              Log in
            </Link>
          </div>
        </div>
        <Example />
      </section>
      <section aria-labelledby="how">
        <h2 id="how" className="sr-only">
          How it works
        </h2>
        <ol className="grid gap-4 sm:grid-cols-3">
          {STEPS.map(({ icon, title, text }, index) => (
            <li key={title} className="flex flex-col gap-2 rounded-2xl bg-surface p-5">
              <Icon name={icon} size={20} />
              <h3 className="font-semibold">
                {index + 1}. {title}
              </h3>
              <p className="text-sm text-muted">{text}</p>
            </li>
          ))}
        </ol>
      </section>
    </main>
  );
}
