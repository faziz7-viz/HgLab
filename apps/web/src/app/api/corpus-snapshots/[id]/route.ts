import { proxyRetrieval, submitRetrieval } from "../../../../lib/retrieval-backend";
export const dynamic = "force-dynamic";
export async function GET(request: Request, context: { params: Promise<{ id: string }> }) { return proxyRetrieval(`corpus-snapshots/${(await context.params).id}${new URL(request.url).search}`, "GET", undefined, fetch, undefined, request.signal); }
