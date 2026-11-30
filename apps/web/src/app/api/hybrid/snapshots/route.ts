import {proxyHybrid, submitHybrid} from "../../../../lib/hybrid-backend";
export const dynamic = "force-dynamic";
export async function GET(request: Request) { return proxyHybrid(`hybrid/snapshots${new URL(request.url).search}`, "GET", undefined, undefined, undefined, request.signal); }
export async function POST(request: Request) { return submitHybrid(request, `hybrid/snapshots${new URL(request.url).search}`); }
