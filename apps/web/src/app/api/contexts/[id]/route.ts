import {proxyContext} from "../../../../lib/context-backend";
export const dynamic = "force-dynamic";
export async function GET(request: Request, context: {params: Promise<{id: string}>}) { return proxyContext(`contexts/${(await context.params).id}${new URL(request.url).search}`, "GET", undefined, undefined, undefined, request.signal); }
