import { type NextRequest, NextResponse } from "next/server";
import { loginCookie, loginPath } from "@/lib/login";

/** Shows visitors who aren't logged in the landing page at the app's own address, and sends them
 * to the login page from any other. This only looks for the cookie, to
 * be quick: the pages and the API check that it is valid. */
export function proxy(request: NextRequest) {
  if (loginCookie(request.headers.get("cookie")) !== null) return NextResponse.next();
  const { pathname, search } = request.nextUrl;
  if (pathname === "/" && search === "") {
    return NextResponse.rewrite(new URL("/welcome", request.url));
  }
  return NextResponse.redirect(new URL(loginPath(pathname + search), request.url));
}

export const config = {
  // Every page except these. Requests under /api get a reply from the API instead.
  matcher: ["/((?!api/|_next/|login$|signup$|forgot-password$|reset-password$|confirm-email$|welcome$|favicon.ico$).*)"],
};
