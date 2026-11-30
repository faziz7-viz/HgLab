import { submitRetry } from "../../../../../lib/ingestion-backend";
export const dynamic="force-dynamic";
export async function POST(request:Request,context:{params:Promise<{id:string}>}){return submitRetry(request,(await context.params).id);}
