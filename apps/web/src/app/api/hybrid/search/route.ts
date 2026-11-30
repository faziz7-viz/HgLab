import {proxyHybrid, submitHybrid} from "../../../../lib/hybrid-backend";
export const dynamic = "force-dynamic";
export async function POST(request: Request) { return submitHybrid(request, `hybrid/search${new URL(request.url).search}`); }
