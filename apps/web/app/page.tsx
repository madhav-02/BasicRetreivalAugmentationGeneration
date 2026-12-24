import { connection } from "next/server";
import { Suspense } from "react";
import { Workspace } from "@/components/workspace";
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
    <main className="mx-auto flex w-full max-w-6xl flex-1 flex-col gap-6 px-6 py-8">
      <header className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2">
        <h1 className="text-2xl font-semibold tracking-tight">
          Ask your documents
        </h1>
        <Suspense
          fallback={
            <Status label="Checking connection…" dot="bg-neutral-400" />
          }
        >
          <ApiStatus />
        </Suspense>
      </header>
      {/* Which chat is open comes from the address, known only in the browser. */}
      <Suspense>
        <Workspace />
      </Suspense>
    </main>
  );
}
