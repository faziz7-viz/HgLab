import {handleBriefRequest} from '../../../../lib/brief-backend.ts';
export const dynamic='force-dynamic';
type Context={params:Promise<{path?:string[]}>};
async function handle(request:Request,{params}:Context){const {path=[]}=await params;return handleBriefRequest(request,'briefs'+(path.length?'/'+path.join('/'):'')+new URL(request.url).search);}
export const GET=handle;
export const POST=handle;
export const PATCH=handle;
