/** This computer's own names. */
const LOCAL_NAMES = new Set(["localhost", "127.0.0.1", "[::1]"]);

function hostOf(headers: Headers): string {
  return headers.get("host")?.toLowerCase() ?? "";
}

/** Where people open the app, or null while it only runs on this computer. */
function publicAddress(): URL | null {
  const url = process.env.APP_URL ? new URL(process.env.APP_URL) : null;
  return url && !LOCAL_NAMES.has(url.hostname) ? url : null;
}

/** Only whether it was addressed to this app, for the few routes that other sites may send
 * you to. */
export function isKnownHost(headers: Headers): boolean {
  const host = hostOf(headers);
  const address = publicAddress();
  return address ? host === address.host : LOCAL_NAMES.has(host.replace(/:\d+$/, ""));
}

/**
 * Whether a request came from this app's own pages.
 *
 * Any website can make your browser send requests here, so these routes refuse requests sent
 * by another site's page, and requests addressed to any name but APP_URL's or, without one,
 * this computer's own (a malicious site can point its own name at 127.0.0.1).
 */
export function isSameOrigin(headers: Headers): boolean {
  if (!isKnownHost(headers)) return false;
  const expected = publicAddress()?.origin ?? `http://${hostOf(headers)}`;

  // Browsers say which page sent a request, in one or both of these headers.
  const origin = headers.get("origin");
  if (origin !== null && origin.toLowerCase() !== expected) return false;
  const site = headers.get("sec-fetch-site");
  return site === null || site === "same-origin" || site === "none";
}
