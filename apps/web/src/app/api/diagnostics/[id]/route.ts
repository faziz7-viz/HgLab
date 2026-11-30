import { proxyRequest } from "../../../../lib/backend";
export const dynamic = "force-dynamic";
export async function GET(_request: Request, context: {params: Promise<{id: string}>}) {
  return proxyRequest(`diagnostics/${(await context.params).id}`, "GET");
}
