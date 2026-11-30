import {proxyHybrid, submitHybrid} from "../../../../../lib/hybrid-backend";
export const dynamic = "force-dynamic";
export async function GET(request: Request, context: {params: Promise<{id: string}>}) { return proxyHybrid(`hybrid/snapshots/${(await context.params).id}${new URL(request.url).search}`, "GET", undefined, undefined, undefined, request.signal); }
