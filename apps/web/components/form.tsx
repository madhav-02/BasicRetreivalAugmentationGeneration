"use client";

import { type FormEvent, type ReactNode, useState } from "react";
import { messageOf } from "@/lib/errors";

const input =
  "w-full rounded-lg border border-line bg-background px-3 py-2 focus-visible:border-muted focus-visible:outline-none";

// The same as in apps/api/app/passwords.py.
const MIN_PASSWORD_LENGTH = 15;

/** One of the short forms for getting into your account. While `onSend` runs it can't be sent
 * again, and if that fails, the reason is shown. */
export function Form({
  action,
  busyAction,
  onSend,
  children,
}: {
  action: string;
  busyAction: string;
  onSend: (text: (name: string) => string) => Promise<void>;
  children?: ReactNode;
}) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setProblem(null);
    try {
      await onSend((name) => String(form.get(name) ?? ""));
    } catch (error) {
      setProblem(messageOf(error));
      setBusy(false);
    }
  }

  return (
    // "post", so that a password can't end up in the address if scripts haven't loaded.
    <form method="post" onSubmit={submit} className="flex flex-col gap-4">
      {children}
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
        {busy ? busyAction : action}
      </button>
    </form>
  );
}

function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <label className="flex flex-col gap-1.5 text-sm font-medium">
      {label}
      {children}
      {hint !== undefined && <span className="font-normal text-muted">{hint}</span>}
    </label>
  );
}

export function UsernameField({ hint }: { hint?: string }) {
  return (
    <Field label="Username" hint={hint}>
      <input
        name="username"
        autoComplete="username"
        autoCapitalize="none"
        spellCheck={false}
        required
        maxLength={30}
        className={input}
      />
    </Field>
  );
}

export function EmailField({ label = "Email", hint }: { label?: string; hint?: string }) {
  return (
    <Field label={label} hint={hint}>
      <input name="email" type="email" autoComplete="email" required className={input} />
    </Field>
  );
}

export function PasswordField({ label = "Password", isNew }: { label?: string; isNew: boolean }) {
  const [visible, setVisible] = useState(false);
  return (
    <Field
      label={label}
      hint={
        isNew
          ? `At least ${MIN_PASSWORD_LENGTH} characters. A few random words work well.`
          : undefined
      }
    >
      <span className="relative">
        <input
          name="password"
          aria-label={label}
          type={visible ? "text" : "password"}
          autoComplete={isNew ? "new-password" : "current-password"}
          required
          minLength={isNew ? MIN_PASSWORD_LENGTH : undefined}
          className={`${input} pr-16`}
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
  );
}
