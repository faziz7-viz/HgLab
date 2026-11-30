import { proxyRetrieval, submitRetrieval } from "../../../../../lib/retrieval-backend";
export const dynamic = "force-dynamic";
export async function POST(request: Request, context: { params: Promise<{ id: string }> }) { return submitRetrieval(request, `corpus-snapshots/${(await context.params).id}/retry${new URL(request.url).search}`); }
