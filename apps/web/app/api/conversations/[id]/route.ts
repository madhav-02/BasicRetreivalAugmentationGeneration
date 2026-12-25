import { forwardToApi } from "@/lib/api";

type Context = { params: Promise<{ id: string }> };

async function forward(request: Request, { params }: Context) {
  // Encoded, so an id can't be used to reach a different part of the API.
  const id = encodeURIComponent((await params).id);
  return forwardToApi(request, `/conversations/${id}`);
}

export { forward as DELETE, forward as GET, forward as PATCH };
