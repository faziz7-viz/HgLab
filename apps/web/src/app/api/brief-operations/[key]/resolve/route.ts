import {handleBriefRequest} from '../../../../../lib/brief-backend.ts';
export const dynamic='force-dynamic';
export async function POST(request:Request,{params}:{params:Promise<{key:string}>}){const {key}=await params;return handleBriefRequest(request,'brief-operations/'+key+'/resolve'+new URL(request.url).search);}
