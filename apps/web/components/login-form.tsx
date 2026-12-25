"use client";

import Link from "next/link";
import { type FormEvent, type ReactNode, useState } from "react";
import { logIn, signUp } from "@/lib/auth";
import { messageOf } from "@/lib/errors";

const field =
  "w-full rounded-lg border border-line bg-background px-3 py-2 focus-visible:border-muted focus-visible:outline-none";

// The same as in apps/api/app/passwords.py.
const MIN_PASSWORD_LENGTH = 15;

function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="flex flex-col gap-1.5 text-sm font-medium">
      {label}
      {children}
      {hint !== undefined && <span className="font-normal text-muted">{hint}</span>}
    </label>
  );
}

/** Logs you in, or creates your account first, and then opens `next`. */
export function LoginForm({ isNew, next }: { isNew: boolean; next: string }) {
  const [visible, setVisible] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = new FormData(event.currentTarget);
    const text = (key: string) => String(form.get(key) ?? "");
    setBusy(true);
    setProblem(null);
    try {
      await (isNew
        ? signUp(text("name"), text("email"), text("password"))
        : logIn(text("email"), text("password")));
      // A full page load, so nothing from before is left on the page.
      window.location.assign(next);
    } catch (error) {
      setProblem(messageOf(error));
      setBusy(false);
    }
  }

  const other = isNew ? "/login" : "/signup";
  return (
    // "post", so that the password can't end up in the address if scripts haven't loaded.
    <form method="post" onSubmit={submit} className="flex flex-col gap-4">
      {isNew && (
        <Field label="Name">
          <input name="name" autoComplete="name" required maxLength={80} className={field} />
        </Field>
      )}
      <Field label="Email">
        <input name="email" type="email" autoComplete="email" required className={field} />
      </Field>
      <Field
        label="Password"
        hint={isNew ? `At least ${MIN_PASSWORD_LENGTH} characters. A few random words work well.` : undefined}
      >
        <span className="relative">
          <input
            name="password"
            aria-label="Password"
            type={visible ? "text" : "password"}
            autoComplete={isNew ? "new-password" : "current-password"}
            required
            minLength={isNew ? MIN_PASSWORD_LENGTH : undefined}
            className={`${field} pr-16`}
          />
          <button
            type="button"
            aria-label={visible ? "Hide password" : "Show password"}
            onClick={() => setVisible(!visible)}
            className="absolute inset-y-0 right-0 px-3 text-sm text-muted hover:text-foreground"
          >
            {visible ? "Hide" : "Show"}
          </button>
        </span>
      </Field>
      {problem !== null && (
        <p role="alert" className="text-sm text-danger">
          {problem}
        </p>
      )}
      <button
        type="submit"
        disabled={busy}
        className="rounded-lg bg-foreground px-4 py-2.5 font-medium text-background hover:opacity-90 disabled:opacity-60"
      >
        {isNew ? (busy ? "Creating your account…" : "Create account") : busy ? "Logging in…" : "Log in"}
      </button>
      <p className="text-center text-sm text-muted">
        {isNew ? "Already have an account? " : "New here? "}
        <Link
          href={next === "/" ? other : `${other}?next=${encodeURIComponent(next)}`}
          className="text-foreground underline"
        >
          {isNew ? "Log in" : "Create an account"}
        </Link>
      </p>
    </form>
  );
}
