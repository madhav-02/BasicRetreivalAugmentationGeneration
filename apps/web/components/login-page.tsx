import { redirect } from "next/navigation";
import { type ReactNode, Suspense } from "react";
import { LoginForm } from "@/components/login-form";
import { safeNext } from "@/lib/login";
import { readUser } from "@/lib/user";

type Search = Promise<Record<string, string | string[] | undefined>>;

/** A small page in the middle of the window, for getting into your account. */
export function AccountPage({ title, children }: { title: string; children: ReactNode }) {
  return (
    <main className="flex flex-1 items-center justify-center px-6 py-10">
      <div className="flex w-full max-w-sm flex-col gap-6">
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        {children}
      </div>
    </main>
  );
}

async function Login({ isNew, search }: { isNew: boolean; search: Search }) {
  const next = safeNext((await search).next);
  if (await readUser()) redirect(next);
  return <LoginForm isNew={isNew} next={next} />;
}

/** The login and sign-up pages, which differ only in their words and one field. */
export function LoginPage({ isNew = false, search }: { isNew?: boolean; search: Search }) {
  return (
    <AccountPage title={isNew ? "Create your account" : "Log in"}>
      <Suspense>
        <Login isNew={isNew} search={search} />
      </Suspense>
    </AccountPage>
  );
}
