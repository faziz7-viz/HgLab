import { proxyRetrieval, submitRetrieval } from "../../../../lib/retrieval-backend";
export const dynamic = "force-dynamic";
export async function POST(request: Request) { return submitRetrieval(request, `dense/search${new URL(request.url).search}`); }
