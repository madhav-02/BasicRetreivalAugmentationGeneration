/** Signing up, logging in and out, and getting back in, through this app's own server. */

import { explained } from "./errors.ts";

async function send(
  path: string,
  fallback: string,
  body?: object,
  method = "POST",
): Promise<void> {
  let response: Response;
  try {
    response = await fetch(`/api/auth/${path}`, {
      method,
      ...(body && {
        headers: { "content-type": "application/json" },
        body: JSON.stringify(body),
      }),
    });
  } catch {
    throw new Error("Can't reach the app");
  }
  if (!response.ok) throw await explained(response, fallback);
}

export function logIn(username: string, password: string): Promise<void> {
  return send("login", "Couldn't log you in", { username, password });
}

export function signUp(username: string, email: string, password: string): Promise<void> {
  return send("signup", "Couldn't create your account", { username, email, password });
}

export function logOut(): Promise<void> {
  return send("logout", "Couldn't sign you out");
}

export function sendConfirmation(): Promise<void> {
  return send("email/send", "Couldn't send the email");
}

/** For a mistyped address. Sends a link to the new one. */
export function correctEmail(email: string): Promise<void> {
  return send("email", "Couldn't change your email", { email }, "PUT");
}

/** With the code from the link in the email. */
export function confirmEmail(code: string): Promise<void> {
  return send("email/confirm", "Couldn't confirm your email", { code });
}

/** Succeeds even if there is no such account, so it doesn't tell who has one. */
export function forgotPassword(username: string): Promise<void> {
  return send("password/forgot", "Couldn't send the email", { username });
}

/** With the code from the link in the email. */
export function resetPassword(code: string, password: string): Promise<void> {
  return send("password/reset", "Couldn't change your password", { code, password });
}
