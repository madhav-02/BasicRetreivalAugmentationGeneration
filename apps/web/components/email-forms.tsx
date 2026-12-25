"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { EmailField, Form, PasswordField, UsernameField } from "@/components/form";
import {
  confirmEmail,
  correctEmail,
  forgotPassword,
  resetPassword,
  sendConfirmation,
} from "@/lib/auth";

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

/** Shown after signing up. Goes on by itself once you come back with your email confirmed. */
export function CheckEmail({ email }: { email: string }) {
  const router = useRouter();
  const [timesSent, setTimesSent] = useState(0);
  const [correcting, setCorrecting] = useState(false);

  useEffect(() => {
    // The page itself opens the app if the email is confirmed by now.
    const check = () => router.refresh();
    window.addEventListener("focus", check);
    return () => window.removeEventListener("focus", check);
  }, [router]);

  return (
    <>
      <p className="wrap-anywhere">
        Open the link we sent to <strong className="font-semibold">{email}</strong> to start using
        the app. It can take a minute, and may be in your spam folder.
      </p>
      {correcting ? (
        <Form
          action="Send the link here"
          busyAction="Sending…"
          onSend={async (text) => {
            await correctEmail(text("email"));
            setCorrecting(false);
            setTimesSent((times) => times + 1);
            router.refresh();
          }}
        >
          <EmailField label="Correct email" />
        </Form>
      ) : (
        <>
          {timesSent > 0 && <p role="status">We sent a new link. Only the newest one works.</p>}
          <Form
            key={timesSent} // ready to be used again
            action="Send the link again"
            busyAction="Sending…"
            onSend={async () => {
              await sendConfirmation();
              setTimesSent((times) => times + 1);
            }}
          />
          <button
            type="button"
            onClick={() => setCorrecting(true)}
            className="self-center text-sm text-muted underline"
          >
            Wrong address? Change it
          </button>
        </>
      )}
    </>
  );
}
