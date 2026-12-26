import { forwardToApi } from "@/lib/api";

export async function GET(
  request: Request,
  { params }: { params: Promise<{ id: string }> },
) {
  const id = encodeURIComponent((await params).id);
  // To where the file is kept, once that is in the cloud.
  return forwardToApi(request, `/documents/${id}/file`, { redirects: true });
}
