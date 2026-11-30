import {submitDraft} from "../../../lib/evidence-draft-backend";
export const dynamic="force-dynamic";
export async function POST(request:Request){return submitDraft(request,`evidence-drafts${new URL(request.url).search}`);}
