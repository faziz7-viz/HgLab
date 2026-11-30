import { proxyRetrieval, submitRetrieval } from "../../../../lib/retrieval-backend";
export const dynamic = "force-dynamic";
export async function GET(request: Request) { return proxyRetrieval(`dense/options${new URL(request.url).search}`, "GET", undefined, fetch, undefined, request.signal); }
