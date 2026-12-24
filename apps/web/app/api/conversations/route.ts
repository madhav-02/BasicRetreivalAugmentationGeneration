import { forwardToApi } from "@/lib/api";

export function GET(request: Request) {
  return forwardToApi(request, "/conversations");
}
