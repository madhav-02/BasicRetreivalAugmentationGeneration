import { connection } from "next/server";
import { Suspense } from "react";
import { Workspace } from "@/components/workspace";
import { checkConnection, type Connection } from "@/lib/health";
import { requireLogin } from "@/lib/user";

const STATUS: Record<Connection, { label: string; dot: string }> = {
  connected: { label: "Connected", dot: "bg-success" },
  "database-down": {
    label: "The API is running but can't reach the database",
    dot: "bg-warning",
  },
  "api-down": { label: "Can't reach the API", dot: "bg-danger" },
};

function Status({ label, dot }: { label: string; dot: string }) {
  return (
    <p role="status" title={label} className="flex items-center p-1">
      <span aria-hidden className={`size-2.5 rounded-full ${dot}`} />
      <span className="sr-only">{label}</span>
    </p>
  );
}

async function ApiStatus() {
  await connection(); // check on every visit, not at build time
  await requireLogin("/");
  return <Status {...STATUS[await checkConnection()]} />;
}

export default function Home() {
  return (
    // The window without the header.
    <div className="flex h-[calc(100dvh-2.75rem)] flex-col">
      <h1 className="sr-only">Ask your documents</h1>
      {/* Which chat is open comes from the address, known only in the browser. */}
      <Suspense>
        <Workspace>
          <Suspense
            fallback={<Status label="Checking connection…" dot="bg-muted" />}
          >
            <ApiStatus />
          </Suspense>
        </Workspace>
      </Suspense>
    </div>
  );
}
