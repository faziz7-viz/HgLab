import { proxyIngestion, submitChunkBuild } from "../../../../../lib/ingestion-backend";
export const dynamic = "force-dynamic";
export async function GET(request: Request, context: { params: Promise<{ id: string }> }) {
  return proxyIngestion(`documents/${(await context.params).id}/chunk-sets${new URL(request.url).search}`, "GET");
}
export async function POST(request: Request, context: { params: Promise<{ id: string }> }) {
  return submitChunkBuild(request, (await context.params).id);
}
