import { forwardToApi } from "@/lib/api";

export async function GET(
  request: Request,
  { params }: { params: Promise<{ id: string; page: string }> },
) {
  const { id, page } = await params;
  const [document, wanted] = [id, page].map(encodeURIComponent);
  return forwardToApi(request, `/documents/${document}/pages/${wanted}`);
}
