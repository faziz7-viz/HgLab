import {proxyHybrid, submitHybrid} from "../../../../../../lib/hybrid-backend";
export const dynamic = "force-dynamic";
export async function POST(request: Request, context: {params: Promise<{id: string}>}) { return submitHybrid(request, `hybrid/snapshots/${(await context.params).id}/retry${new URL(request.url).search}`); }
