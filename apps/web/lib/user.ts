import "server-only";
import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { cache } from "react";
import { API_URL } from "./api";
import { loginCookie, loginPath } from "./login";

export type User = { id: string; name: string; email: string; email_confirmed: boolean };

/** Who is logged in. Null if nobody is, and undefined if the API can't be asked. */
export const readUser = cache(async (): Promise<User | null | undefined> => {
  const cookie = loginCookie((await headers()).get("cookie"));
  if (cookie === null) return null;
  try {
    const response = await fetch(`${API_URL}/auth/me`, {
      headers: { cookie },
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    });
    if (response.ok) return await response.json();
    return response.status === 401 ? null : undefined;
  } catch {
    return undefined;
  }
});

/** Whether people can log in with Google here. */
export async function canUseGoogle(): Promise<boolean> {
  try {
    const response = await fetch(`${API_URL}/auth/options`, {
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    });
    return response.ok && (await response.json()).google === true;
  } catch {
    return false;
  }
}

/** Sends you to the login page if your login has ended, or back to your inbox if you haven't
 * confirmed your email. */
export async function requireLogin(page: string): Promise<void> {
  const user = await readUser();
  if (user === null) redirect(loginPath(page));
  if (user?.email_confirmed === false) redirect("/check-email");
}
