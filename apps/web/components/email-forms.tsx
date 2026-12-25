"use client";

import Link from "next/link";
import { useState } from "react";
import { Form, PasswordField, UsernameField } from "@/components/form";
import { confirmEmail, forgotPassword, resetPassword } from "@/lib/auth";

/** The code from the link in the email. It comes after the #, which isn't sent to the server. */
function code(): string {
  return window.location.hash.slice(1);
}

function Done({ text, link, href }: { text: string; link: string; href: string }) {
  return (
    <div role="status" className="flex flex-col gap-4">
      <p>{text}</p>
      <Link href={href} className="self-start underline">
        {link}
      </Link>
    </div>
  );
}

export function ForgotPasswordForm() {
  const [sent, setSent] = useState(false);
  if (sent) {
    return (
      <Done
        text="If this account has a confirmed email address, a link is on its way. It works for 30 minutes. Check your spam folder too."
        link="Back to log in"
        href="/login"
      />
    );
  }
  return (
    <Form
      action="Email me a link"
      busyAction="Sending…"
      onSend={async (text) => {
        await forgotPassword(text("username"));
        setSent(true);
      }}
    >
      <UsernameField />
    </Form>
  );
}

export function ResetPasswordForm() {
  const [changed, setChanged] = useState(false);
  if (changed) {
    return (
      <Done
        text="Your password is changed, and you are logged out everywhere."
        link="Log in"
        href="/login"
      />
    );
  }
  return (
    <Form
      action="Change password"
      busyAction="Changing…"
      onSend={async (text) => {
        await resetPassword(code(), text("password"));
        setChanged(true);
      }}
    >
      <PasswordField label="New password" isNew />
    </Form>
  );
}

/** Asks for a click, because some mail programs open every link to check it, and that alone
 * mustn't confirm an address. */
export function ConfirmEmailForm() {
  const [confirmed, setConfirmed] = useState(false);
  if (confirmed) {
    return <Done text="Thank you, your email is confirmed." link="Open the app" href="/" />;
  }
  return (
    <Form
      action="Confirm my email"
      busyAction="Confirming…"
      onSend={async () => {
        await confirmEmail(code());
        setConfirmed(true);
      }}
    />
  );
}
