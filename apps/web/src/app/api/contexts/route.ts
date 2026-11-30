import {submitContext} from "../../../lib/context-backend";
export const dynamic = "force-dynamic";
export async function POST(request: Request) { return submitContext(request, `contexts${new URL(request.url).search}`); }
