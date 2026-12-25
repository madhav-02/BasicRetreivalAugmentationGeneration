import "server-only";
import { apiCookies, loginPath } from "./login";
import { isKnownHost, isSameOrigin } from "./same-origin";

export const API_URL = process.env.API_URL ?? "http://127.0.0.1:8000";

/**
 * Passes a browser request on to the API, streaming both ways so that large files are
 * never held in memory. Only the headers the API needs are passed on.
 */
export async function forwardToApi(
  request: Request,
  path: `/${string}`,
  {
    redirects = false,
    fromOtherSites = false,
  }: {
    /** Lets the API send the browser elsewhere. */
    redirects?: boolean;
    /** Only for a GET that is safe for any website to link to. */
    fromOtherSites?: boolean;
  } = {},
): Promise<Response> {
  const allowed = fromOtherSites ? isKnownHost : isSameOrigin;
  if (!allowed(request.headers)) {
    return Response.json({ detail: "Cross-site request" }, { status: 403 });
  }

  // The API logs everything it does for this request under the same ID.
  const requestId = crypto.randomUUID();
  const headers = new Headers({ "x-request-id": requestId });
  for (const name of ["content-type", "content-length", "user-agent"]) {
    const value = request.headers.get(name);
    if (value !== null) headers.set(name, value);
  }
  const cookies = apiCookies(request.headers.get("cookie"));
  if (cookies !== null) headers.set("cookie", cookies);
  // Whoever connected to this server or, once the app is behind a proxy, to that proxy. Anything
  // before the last comma was sent by the browser and could be made up.
  const address = request.headers.get("x-forwarded-for")?.split(",").at(-1)?.trim();
  if (address) headers.set("x-client-address", address);
  const init: RequestInit & { duplex: "half" } = {
    method: request.method,
    headers,
    body: request.body,
    cache: "no-store",
    redirect: redirects ? "manual" : "error",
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
    const location = response.headers.get("location");
    if (redirects && location !== null) replyHeaders.set("location", location);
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
