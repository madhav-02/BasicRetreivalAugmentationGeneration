import { connection } from "next/server";
import { Suspense } from "react";
import { Ask } from "@/components/ask";
import { Documents } from "@/components/documents";
import { checkConnection, type Connection } from "@/lib/health";

const STATUS: Record<Connection, { label: string; dot: string }> = {
  connected: { label: "Connected", dot: "bg-green-600" },
  "database-down": {
    label: "The API is running but can't reach the database",
    dot: "bg-amber-500",
  },
  "api-down": { label: "Can't reach the API", dot: "bg-red-600" },
};

function Status({ label, dot }: { label: string; dot: string }) {
  return (
    <p role="status" className="flex items-center gap-2 text-sm">
      <span aria-hidden className={`size-2.5 rounded-full ${dot}`} />
      {label}
    </p>
  );
}

async function ApiStatus() {
  await connection(); // check on every visit, not at build time
  return <Status {...STATUS[await checkConnection()]} />;
}

export default function Home() {
  return (
    <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col gap-8 px-6 py-12">
      <h1 className="text-3xl font-semibold tracking-tight">
        Ask your documents
      </h1>
      <p className="text-neutral-600 dark:text-neutral-400">
        Answers come only from the PDFs below, with the pages they came from.
      </p>
      <Ask />
      <Documents />
      <Suspense
        fallback={<Status label="Checking connection…" dot="bg-neutral-400" />}
      >
        <ApiStatus />
      </Suspense>
    </main>
  );
}
