import { proxyIngestion } from "../../../../../lib/ingestion-backend";
export const dynamic = "force-dynamic";
export async function GET(request: Request, context: { params: Promise<{ id: string }> }) {
  return proxyIngestion(`chunk-sets/${(await context.params).id}/chunks${new URL(request.url).search}`, "GET");
}
