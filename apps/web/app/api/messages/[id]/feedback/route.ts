import { forwardToApi } from "@/lib/api";

export async function PUT(
  request: Request,
  { params }: { params: Promise<{ id: string }> },
) {
  const id = encodeURIComponent((await params).id);
  return forwardToApi(request, `/conversations/messages/${id}/feedback`);
}
