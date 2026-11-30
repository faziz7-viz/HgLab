import {handleBriefRequest} from '../../../../lib/brief-backend.ts';
export const dynamic='force-dynamic';
export async function GET(request:Request,{params}:{params:Promise<{id:string}>}){const {id}=await params;return handleBriefRequest(request,'exports/'+id+new URL(request.url).search);}
