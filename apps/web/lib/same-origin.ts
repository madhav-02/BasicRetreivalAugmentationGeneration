/**
 * Whether a request came from this app's own pages, opened on this computer.
 *
 * Any website can make your browser send requests to localhost, so these routes refuse
 * requests sent by another site's page, and requests addressed to any name but this
 * computer's own (a malicious site can point its own name at 127.0.0.1).
 */
const LOCAL_NAMES = new Set(["localhost", "127.0.0.1", "[::1]"]);

export function isSameOrigin(headers: Headers): boolean {
  const host = headers.get("host")?.toLowerCase() ?? "";
  if (!LOCAL_NAMES.has(host.replace(/:\d+$/, ""))) return false;

  // Browsers say which page sent a request, in one or both of these headers.
  const origin = headers.get("origin");
  if (origin !== null && origin.toLowerCase() !== `http://${host}`) return false;
  const site = headers.get("sec-fetch-site");
  return site === null || site === "same-origin" || site === "none";
}
