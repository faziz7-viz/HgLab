import { proxyIngestion, submitImport } from "../../../lib/ingestion-backend";
export const dynamic="force-dynamic";
export async function GET(request:Request){return proxyIngestion(`documents${new URL(request.url).search}`,"GET");}
export async function POST(request:Request){return submitImport(request);}
