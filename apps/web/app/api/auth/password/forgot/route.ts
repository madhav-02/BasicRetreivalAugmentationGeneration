import { forwardToApi } from "@/lib/api";

export function POST(request: Request) {
  return forwardToApi(request, "/auth/password/forgot");
}
