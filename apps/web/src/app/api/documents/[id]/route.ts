import { proxyIngestion, submitMetadataCorrection } from "../../../../lib/ingestion-backend";
export const dynamic="force-dynamic";
export async function GET(_request:Request,context:{params:Promise<{id:string}>}){return proxyIngestion(`documents/${(await context.params).id}`,"GET");}
export async function PATCH(request:Request,context:{params:Promise<{id:string}>}){return submitMetadataCorrection(request,(await context.params).id);}
