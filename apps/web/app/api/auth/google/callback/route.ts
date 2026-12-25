import { forwardToApi } from "@/lib/api";

/** Google sends the browser here. Whether this browser asked for it is checked by the API. */
export function GET(request: Request) {
  const { search } = new URL(request.url);
  return forwardToApi(request, `/auth/google/callback${search}`, {
    redirects: true,
    fromOtherSites: true,
  });
}
