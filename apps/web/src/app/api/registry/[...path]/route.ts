import {proxyRegistry,submitRegistry} from "../../../../lib/registry-backend";
export const dynamic="force-dynamic";
type RouteContext={params:Promise<{path:string[]}>};
export async function GET(request:Request,context:RouteContext){const {path}=await context.params;return proxyRegistry(path.join("/")+new URL(request.url).search,"GET",undefined,fetch,undefined,request.signal);}
export async function POST(request:Request,context:RouteContext){const {path}=await context.params;return submitRegistry(request,path.join("/")+new URL(request.url).search);}
