import {proxyDraft} from "../../../../lib/evidence-draft-backend";
export const dynamic="force-dynamic";
export async function GET(request:Request,context:{params:Promise<{id:string}>}){return proxyDraft(`evidence-drafts/${(await context.params).id}${new URL(request.url).search}`,"GET",undefined,undefined,undefined,request.signal);}
