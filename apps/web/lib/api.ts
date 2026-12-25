import "server-only";
import { loginCookie, loginPath } from "./login";
import { isSameOrigin } from "./same-origin";

export const API_URL = process.env.API_URL ?? "http://127.0.0.1:8000";

/**
 * Passes a browser request on to the API, streaming both ways so that large files are
 * never held in memory. Only the headers the API needs are passed on.
 */
export async function forwardToApi(
  request: Request,
  path: `/${string}`,
): Promise<Response> {
  if (!isSameOrigin(request.headers)) {
    return Response.json({ detail: "Cross-site request" }, { status: 403 });
  }

  // The API logs everything it does for this request under the same ID.
  const requestId = crypto.randomUUID();
  const headers = new Headers({ "x-request-id": requestId });
  for (const name of ["content-type", "content-length", "user-agent"]) {
    const value = request.headers.get(name);
    if (value !== null) headers.set(name, value);
  }
  const login = loginCookie(request.headers.get("cookie"));
  if (login !== null) headers.set("cookie", login);
  const init: RequestInit & { duplex: "half" } = {
    method: request.method,
    headers,
    body: request.body,
    cache: "no-store",
    redirect: "error",
    signal: request.signal, // stop the API's work if the browser goes away
    duplex: "half", // required when the body is a stream
  };

  try {
    const response = await fetch(`${API_URL}${path}`, init);
    if (response.status === 401 && request.headers.get("sec-fetch-mode") === "navigate") {
      // A file opened in its own tab: the login page helps more than an error message.
      await response.body?.cancel();
      const { pathname } = new URL(request.url);
      return new Response(null, { status: 303, headers: { location: loginPath(pathname) } });
    }
    const replyHeaders = new Headers({
      "content-type":
        response.headers.get("content-type") ?? "application/octet-stream",
      "cache-control": "no-store",
      // An uploaded file is only ever treated as the type we say it is.
      "x-content-type-options": "nosniff",
      "x-request-id": requestId,
    });
    const disposition = response.headers.get("content-disposition");
    if (disposition !== null) replyHeaders.set("content-disposition", disposition);
    for (const cookie of response.headers.getSetCookie()) {
      replyHeaders.append("set-cookie", cookie);
    }
    return new Response(response.body, {
      status: response.status,
      headers: replyHeaders,
    });
  } catch (error) {
    if (!request.signal.aborted) console.error(`Request ${requestId} failed: ${path}`, error);
    return Response.json({ detail: "Can't reach the API" }, { status: 502 });
  }
}
