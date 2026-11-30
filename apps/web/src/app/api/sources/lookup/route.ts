import { submitLookup } from "../../../../lib/ingestion-backend";

export const dynamic="force-dynamic";
export async function POST(request:Request){return submitLookup(request);}
