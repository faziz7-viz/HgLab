import { proxyRetrieval, submitRetrieval } from "../../../lib/retrieval-backend";
export const dynamic = "force-dynamic";
export async function GET(request: Request) { return proxyRetrieval(`corpus-snapshots${new URL(request.url).search}`, "GET", undefined, fetch, undefined, request.signal); }
export async function POST(request: Request) { return submitRetrieval(request, `corpus-snapshots${new URL(request.url).search}`); }
