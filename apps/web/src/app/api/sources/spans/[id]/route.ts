import { proxyIngestion } from "../../../../../lib/ingestion-backend";
export const dynamic="force-dynamic";
export async function GET(_request:Request,context:{params:Promise<{id:string}>}){return proxyIngestion(`sources/spans/${(await context.params).id}`,"GET");}
