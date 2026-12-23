import { forwardToApi } from "@/lib/api";

export function GET(request: Request) {
  return forwardToApi(request, "/documents");
}

export function POST(request: Request) {
  return forwardToApi(request, "/documents");
}
