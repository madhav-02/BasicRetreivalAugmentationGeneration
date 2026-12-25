"use client";

import { useState } from "react";
import { Icon, type IconName } from "@/components/icons";
import { useDropdown } from "@/components/use-dropdown";
import { logOut, sendConfirmation } from "@/lib/auth";
import { messageOf } from "@/lib/errors";
import type { User } from "@/lib/user";

const row = "flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left hover:bg-surface";

// Only the look of it for now, so choosing one just closes the menu.
const COMING: { label: string; icon: IconName }[] = [
  { label: "Profile", icon: "person" },
  { label: "About Developer", icon: "code" },
];

/** Shown until you confirm your email, without which a forgotten password can't be reset. */
function Unconfirmed() {
  const [state, setState] = useState<"idle" | "sending" | "sent">("idle");
  const [problem, setProblem] = useState<string | null>(null);

  async function send() {
    if (state === "sending") return;
    setState("sending");
    setProblem(null);
    try {
      await sendConfirmation();
      setState("sent");
    } catch (error) {
      setProblem(messageOf(error));
      setState("idle");
    }
  }

  return (
    <div role="status" className="mt-1.5 text-warning">
      {state === "sent" ? (
        "Check your inbox for the link."
      ) : (
        <>
          Not confirmed yet.{" "}
          <button type="button" onClick={send} className="underline">
            Send the link again
          </button>
        </>
      )}
      {problem !== null && <p className="text-danger">{problem}</p>}
    </div>
  );
}

export function ProfileMenu({ user: { name, email, email_confirmed } }: { user: User }) {
  const { open, setOpen, area, onKeyDown } = useDropdown();
  const [problem, setProblem] = useState<string | null>(null);

  async function signOut() {
    setProblem(null);
    try {
      await logOut();
      // A full page load, so nothing of yours is left on the page.
      // eslint-disable-next-line @next/next/no-location-assign-relative-destination
      window.location.assign("/login");
    } catch (error) {
      setProblem(messageOf(error));
    }
  }

  return (
    <div ref={area} onKeyDown={onKeyDown} className="relative">
      <button
        type="button"
        aria-label="Your profile"
        title="Your profile"
        aria-expanded={open}
        onClick={() => setOpen((shown) => !shown)}
        className={`flex size-8 items-center justify-center rounded-full border border-line hover:bg-line ${open ? "bg-line" : "bg-background"}`}
      >
        <Icon name="person" />
      </button>
      {open && (
        <div className="absolute top-full right-0 z-40 mt-2 w-60 rounded-xl border border-line bg-background p-1 text-sm shadow-lg">
          <div className="mb-1 border-b border-line px-2.5 py-2">
            <p className="truncate font-medium">{name}</p>
            <p className="truncate text-muted" title={email}>
              {email}
            </p>
            {!email_confirmed && <Unconfirmed />}
          </div>
          <ul>
            {COMING.map(({ label, icon }) => (
              <li key={label}>
                <button type="button" onClick={() => setOpen(false)} className={row}>
                  <Icon name={icon} size={16} />
                  {label}
                </button>
              </li>
            ))}
            <li className="mt-1 border-t border-line pt-1">
              <button type="button" onClick={signOut} className={row}>
                <Icon name="signOut" size={16} />
                Sign Out
              </button>
            </li>
          </ul>
          {problem !== null && (
            <p role="alert" className="px-2.5 py-2 text-danger">
              {problem}
            </p>
          )}
        </div>
      )}
    </div>
  );
}
