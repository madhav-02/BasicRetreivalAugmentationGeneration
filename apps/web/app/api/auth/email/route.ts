import { forwardToApi } from "@/lib/api";

export function PUT(request: Request) {
  return forwardToApi(request, "/auth/email");
}
