import {proxyRun,submitRun,streamRunEvents} from '../../../../lib/run-backend.ts';
export const dynamic='force-dynamic';
type Context={params:Promise<{path?:string[]}>};
export async function GET(request:Request,{params}:Context){
 const {path=[]}=await params;
 if(path.length===2&&path[1]==='events')return streamRunEvents(request,path[0]);
 return proxyRun(path.join('/')+new URL(request.url).search,'GET',undefined,fetch,undefined,request.signal);
}
export async function POST(request:Request,{params}:Context){const {path=[]}=await params;return submitRun(request,path.join('/')+new URL(request.url).search);}
