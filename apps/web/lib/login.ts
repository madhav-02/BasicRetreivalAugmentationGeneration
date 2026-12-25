/** Which cookie shows that you are logged in, and where to go before and after logging in. */

/** The first is used over HTTPS (see apps/api/app/logins.py). */
const LOGIN_COOKIES = ["__Host-session", "session"];

/** Only the login from a Cookie header, or null without one. Whether it is still valid is
 * for the API to say. */
export function loginCookie(header: string | null): string | null {
  const cookies = (header ?? "").split(";").map((cookie) => cookie.trim());
  const login = cookies.filter((cookie) =>
    LOGIN_COOKIES.some((name) => cookie.startsWith(`${name}=`)),
  );
  return login.length > 0 ? login.join("; ") : null;
}

/** The login page, which afterwards opens `next`. */
export function loginPath(next: string): string {
  return next === "/" ? "/login" : `/login?next=${encodeURIComponent(next)}`;
}

/** `next` from the address, if it is a page of this app. Anyone can write a link to the login
 * page, so it must not be able to send you to another website afterwards. */
export function safeNext(next: unknown): string {
  if (typeof next !== "string" || !next.startsWith("/")) return "/";
  const here = "http://here.invalid";
  try {
    const url = new URL(next, here);
    // Checked again after tidying up, as "/.//elsewhere.example" becomes "//elsewhere.example".
    const path = `${url.pathname}${url.search}`;
    return url.origin === here && !path.startsWith("//") ? path : "/";
  } catch {
    return "/";
  }
}
