import { forwardToApi } from "@/lib/api";

export async function GET(
  request: Request,
  { params }: { params: Promise<{ id: string }> },
) {
  const id = encodeURIComponent((await params).id);
  return forwardToApi(request, `/documents/${id}/file`);
}
