import {proxyHybrid, submitHybrid} from "../../../../lib/hybrid-backend";
export const dynamic = "force-dynamic";
export async function GET(request: Request) { return proxyHybrid(`hybrid/options${new URL(request.url).search}`, "GET", undefined, undefined, undefined, request.signal); }
