/** This computer's own names. */
const LOCAL_NAMES = new Set(["localhost", "127.0.0.1", "[::1]"]);

function hostOf(headers: Headers): string {
  return headers.get("host")?.toLowerCase() ?? "";
}

/** Only whether it was addressed to this computer, for the few routes that other sites may
 * send you to. */
export function isKnownHost(headers: Headers): boolean {
  return LOCAL_NAMES.has(hostOf(headers).replace(/:\d+$/, ""));
}

/**
 * Whether a request came from this app's own pages, opened on this computer.
 *
 * Any website can make your browser send requests to localhost, so these routes refuse
 * requests sent by another site's page, and requests addressed to any name but this
 * computer's own (a malicious site can point its own name at 127.0.0.1).
 */
export function isSameOrigin(headers: Headers): boolean {
  if (!isKnownHost(headers)) return false;
  const host = hostOf(headers);

  // Browsers say which page sent a request, in one or both of these headers.
  const origin = headers.get("origin");
  if (origin !== null && origin.toLowerCase() !== `http://${host}`) return false;
  const site = headers.get("sec-fetch-site");
  return site === null || site === "same-origin" || site === "none";
}
