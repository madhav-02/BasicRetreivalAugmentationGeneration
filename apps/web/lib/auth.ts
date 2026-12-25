/** Signing up, logging in and logging out, through this app's own server. */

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

export function logIn(email: string, password: string): Promise<void> {
  return post("login", "Couldn't log you in", { email, password });
}

export function signUp(name: string, email: string, password: string): Promise<void> {
  return post("signup", "Couldn't create your account", { name, email, password });
}

export function logOut(): Promise<void> {
  return post("logout", "Couldn't sign you out");
}
