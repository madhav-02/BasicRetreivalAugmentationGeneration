/** Signing up, logging in and out, and getting back in, through this app's own server. */

import { explained } from "./errors.ts";

async function post(path: string, fallback: string, body?: object): Promise<void> {
  let response: Response;
  try {
    response = await fetch(`/api/auth/${path}`, {
      method: "POST",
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
  return post("login", "Couldn't log you in", { username, password });
}

export function signUp(username: string, email: string, password: string): Promise<void> {
  return post("signup", "Couldn't create your account", { username, email, password });
}

export function logOut(): Promise<void> {
  return post("logout", "Couldn't sign you out");
}

export function sendConfirmation(): Promise<void> {
  return post("email/send", "Couldn't send the email");
}

/** With the code from the link in the email. */
export function confirmEmail(code: string): Promise<void> {
  return post("email/confirm", "Couldn't confirm your email", { code });
}

/** Succeeds even if there is no such account, so it doesn't tell who has one. */
export function forgotPassword(username: string): Promise<void> {
  return post("password/forgot", "Couldn't send the email", { username });
}

/** With the code from the link in the email. */
export function resetPassword(code: string, password: string): Promise<void> {
  return post("password/reset", "Couldn't change your password", { code, password });
}
