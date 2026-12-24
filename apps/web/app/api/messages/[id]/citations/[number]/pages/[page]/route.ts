import { forwardToApi } from "@/lib/api";

type Params = { id: string; number: string; page: string };

export async function GET(
  request: Request,
  { params }: { params: Promise<Params> },
) {
  const { id, number, page } = await params;
  const [message, citation, wanted] = [id, number, page].map(encodeURIComponent);
  return forwardToApi(
    request,
    `/conversations/messages/${message}/citations/${citation}/pages/${wanted}`,
  );
}
