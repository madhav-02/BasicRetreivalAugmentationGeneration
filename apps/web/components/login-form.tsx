"use client";

import Link from "next/link";
import { Field, Form, input, PasswordField, UsernameField } from "@/components/form";
import { logIn, signUp } from "@/lib/auth";

/** Logs you in, or creates your account first, and then opens `next`. */
export function LoginForm({ isNew, next }: { isNew: boolean; next: string }) {
  const other = isNew ? "/login" : "/signup";
  return (
    <>
      <Form
        action={isNew ? "Create account" : "Log in"}
        busyAction={isNew ? "Creating your account…" : "Logging in…"}
        onSend={async (text) => {
          await (isNew
            ? signUp(text("username"), text("email"), text("password"))
            : logIn(text("username"), text("password")));
          // A full page load, so nothing from before is left on the page.
          window.location.assign(next);
        }}
      >
        <UsernameField hint={isNew ? "3 to 30 letters, numbers, dots or dashes." : undefined} />
        {isNew && (
          <Field label="Email" hint="Only used if you forget your password.">
            <input name="email" type="email" autoComplete="email" required className={input} />
          </Field>
        )}
        <PasswordField isNew={isNew} />
        {!isNew && (
          <Link href="/forgot-password" className="self-end text-sm text-muted underline">
            Forgot your password?
          </Link>
        )}
      </Form>
      <p className="text-center text-sm text-muted">
        {isNew ? "Already have an account? " : "New here? "}
        <Link
          href={next === "/" ? other : `${other}?next=${encodeURIComponent(next)}`}
          className="text-foreground underline"
        >
          {isNew ? "Log in" : "Create an account"}
        </Link>
      </p>
    </>
  );
}
