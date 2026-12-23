import { forwardToApi } from "@/lib/api";

/** The answer comes back as server-sent events, passed on as they arrive. */
export function POST(request: Request) {
  return forwardToApi(request, "/ask");
}
