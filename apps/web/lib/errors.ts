import { loginPath } from "./login.ts";

/** The API's own message for a failed request, or `fallback` if it didn't send one. */
export async function explained(
  response: Response,
  fallback: string,
): Promise<Error> {
  const body: unknown = await response.json().catch(() => null);
  const detail =
    typeof body === "object" && body !== null && "detail" in body
      ? body.detail
      : null;
  return new Error(typeof detail === "string" ? detail : fallback);
}

/** The same, for requests that need a login. If yours has ended, the login page opens. */
export async function failure(
  response: Response,
  fallback: string,
): Promise<Error> {
  if (response.status === 401 && typeof window !== "undefined") {
    const { pathname, search } = window.location;
    window.location.assign(loginPath(pathname + search));
  }
  return explained(response, fallback);
}

export function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : "Something went wrong";
}
