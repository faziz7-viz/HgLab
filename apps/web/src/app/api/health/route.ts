import { proxyRequest } from "../../../lib/backend";
export const dynamic = "force-dynamic";
export function GET() { return proxyRequest("health", "GET"); }
