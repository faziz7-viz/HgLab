import {handleRemovalRequest} from "../../../../../lib/ingestion-backend";
export const dynamic="force-dynamic";
export async function POST(request:Request,context:{params:Promise<{id:string}>}){
 return handleRemovalRequest(request,(await context.params).id,"remove");
}
