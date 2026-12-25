/** Which cookie shows that you are logged in, and where to go before and after logging in. */

/** The first is used over HTTPS (see apps/api/app/logins.py). */
const LOGIN_COOKIES = ["__Host-session", "session"];
/** Lasts only while you are at Google. */
const GOOGLE_COOKIES = ["__Host-google-login", "google-login"];

function only(names: string[], header: string | null): string | null {
  const cookies = (header ?? "").split(";").map((cookie) => cookie.trim());
  const wanted = cookies.filter((cookie) =>
    names.some((name) => cookie.startsWith(`${name}=`)),
  );
  return wanted.length > 0 ? wanted.join("; ") : null;
}

/** Only the login from a Cookie header, or null without one. Whether it is still valid is
 * for the API to say. */
export function loginCookie(header: string | null): string | null {
  return only(LOGIN_COOKIES, header);
}

/** Every cookie that the API uses. */
export function apiCookies(header: string | null): string | null {
  return only([...LOGIN_COOKIES, ...GOOGLE_COOKIES], header);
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

const PROBLEMS = new Map([
  ["google", "Couldn't log you in with Google. Try again."],
  ["disabled", "This account is turned off."],
]);

/** What went wrong at Google, from the address. Only known problems, so that a link to the
 * login page can't put someone else's words on it. */
export function problemOf(problem: unknown): string | null {
  return (typeof problem === "string" && PROBLEMS.get(problem)) || null;
}
