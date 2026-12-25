import { redirect } from "next/navigation";
import { type ReactNode, Suspense } from "react";
import { GoogleButton } from "@/components/google-button";
import { LoginForm } from "@/components/login-form";
import { problemOf, safeNext } from "@/lib/login";
import { canUseGoogle, readUser } from "@/lib/user";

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
  const { next: wanted, problem: code } = await search;
  const next = safeNext(wanted);
  if (await readUser()) redirect(next);
  const problem = problemOf(code);
  return (
    <>
      {problem !== null && (
        <p role="alert" className="text-sm text-danger">
          {problem}
        </p>
      )}
      {(await canUseGoogle()) && <GoogleButton />}
      <LoginForm isNew={isNew} next={next} />
    </>
  );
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
