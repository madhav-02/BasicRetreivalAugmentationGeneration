import { redirect } from "next/navigation";
import { Suspense } from "react";
import { LoginForm } from "@/components/login-form";
import { safeNext } from "@/lib/login";
import { readUser } from "@/lib/user";

type Search = Promise<Record<string, string | string[] | undefined>>;

async function Form({ isNew, search }: { isNew: boolean; search: Search }) {
  const next = safeNext((await search).next);
  if (await readUser()) redirect(next);
  return <LoginForm isNew={isNew} next={next} />;
}

/** The login and sign-up pages, which differ only in their words and one field. */
export function LoginPage({ isNew = false, search }: { isNew?: boolean; search: Search }) {
  return (
    <main className="flex flex-1 items-center justify-center px-6 py-10">
      <div className="flex w-full max-w-sm flex-col gap-6">
        <h1 className="text-2xl font-semibold tracking-tight">
          {isNew ? "Create your account" : "Log in"}
        </h1>
        <Suspense>
          <Form isNew={isNew} search={search} />
        </Suspense>
      </div>
    </main>
  );
}
