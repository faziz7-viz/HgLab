import {proxyGraph,submitGraph} from '../../../../lib/graph-backend';
export const dynamic='force-dynamic';
export async function GET(request:Request,{params}:{params:Promise<{path:string[]}>}){const {path}=await params;return proxyGraph(path.join('/')+new URL(request.url).search,'GET',undefined,fetch,undefined,request.signal);}
export async function POST(request:Request,{params}:{params:Promise<{path:string[]}>}){const {path}=await params;return submitGraph(request,path.join('/')+new URL(request.url).search);}
