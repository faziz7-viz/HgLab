// Server routes only. No provider keys or user-selected upstream URLs.
const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const messages: Record<string, string[]> = {
  CONTROLLED_FAILURE: ["Controlled test failure."],
  DATABASE_UNAVAILABLE: ["Database unavailable.", "Database unavailable. Check local database status.", "Request may be saved, but its trace status could not be updated."],
  NOT_FOUND: ["Request record not found."],
  INVALID_REQUEST: ["Use only mode: success or failure."],
};

function error(status: number, code: string, message: string) {
  const request_id = crypto.randomUUID();
  console.warn(JSON.stringify({event:"proxy_error",request_id,code}));
  return Response.json({code, message, request_id, retryable:status === 502 || status === 503}, {status, headers:{"Cache-Control":"no-store"}});
}

function knownRecord(data: Record<string, unknown>) {
  const goodMessage = data.code === null ? data.message === "Request saved." : typeof data.code === "string" && messages[data.code]?.includes(String(data.message));
  return typeof data.request_id === "string" && uuid.test(data.request_id)
    && typeof data.trace_id === "string" && uuid.test(data.trace_id)
    && ["succeeded","failed"].includes(data.status as string)
    && ["disabled","pending","submitted","failed"].includes(data.trace_delivery_status as string)
    && typeof data.created_at === "string" && /^\d{4}-\d{2}-\d{2}T[0-9:.+Z-]+$/.test(data.created_at) && Number.isFinite(Date.parse(data.created_at))
    && typeof data.retryable === "boolean" && goodMessage;
}

export async function proxyRequest(path: string, method: "GET" | "POST", body?: unknown, fetcher: typeof fetch = fetch, base = process.env.API_BASE_URL ?? "http://127.0.0.1:8000") {
  const validPath = method === "POST" ? path === "diagnostics" : ["health","ready"].includes(path) || path.startsWith("diagnostics/") && uuid.test(path.slice(12));
  if (!validPath) return error(400,"INVALID_REQUEST","Unknown diagnostic route.");
  if (method === "POST" && (!body || typeof body !== "object" || Array.isArray(body) || Object.keys(body).length !== 1 || !("mode" in body) || typeof body.mode !== "string" || !["success","failure"].includes(body.mode))) {
    return error(400,"INVALID_REQUEST","Choose success or failure.");
  }
  let upstream: URL;
  try {
    upstream = new URL(base);
    if (upstream.protocol !== "http:" || !["127.0.0.1","localhost","[::1]"].includes(upstream.hostname) || upstream.username || upstream.password || upstream.search || upstream.hash || upstream.pathname !== "/") throw new Error();
  } catch {
    return error(503,"INVALID_CONFIGURATION","The local API address is not configured correctly.");
  }
  try {
    const response = await fetcher(new URL(`/api/v1/${path}`, upstream), {
      method, headers:{"Content-Type":"application/json"},
      ...(method === "POST" ? {body:JSON.stringify(body)} : {}),
      cache:"no-store", redirect:"error", signal:AbortSignal.timeout(8000),
    });
    const data = await response.json() as Record<string, unknown>;
    if (!data || typeof data !== "object" || Array.isArray(data)) throw new Error();
    let safe: Record<string, unknown>;
    if (path === "health" && data.status === "ok" && data.milestone === "M01") {
      safe = {status:"ok",milestone:"M01"};
    } else if (path === "ready" && ["ready","degraded","unavailable"].includes(data.status as string) && ["available","unavailable"].includes(data.database as string) && ["configured","disabled"].includes(data.tracing as string)) {
      safe = {status:data.status,database:data.database,tracing:data.tracing};
    } else if (knownRecord(data)) {
      safe = Object.fromEntries(["request_id","trace_id","status","trace_delivery_status","created_at","code","message","retryable"].map(key => [key,data[key]]));
    } else if (typeof data.code === "string" && messages[data.code]?.includes(String(data.message)) && typeof data.request_id === "string" && uuid.test(data.request_id) && typeof data.retryable === "boolean") {
      safe = {code:data.code,message:data.message,request_id:data.request_id,retryable:data.retryable};
    } else {
      throw new Error();
    }
    return Response.json(safe, {status:response.status, headers:{"Cache-Control":"no-store"}});
  } catch {
    return error(502,"BACKEND_UNAVAILABLE","The local API did not return a valid response. Check that it is running.");
  }
}

export async function submitDiagnostic(request: Request) {
  const origin = request.headers.get("origin");
  // NextRequest normalizes 127.0.0.1 to localhost. Preserve the browser's Host
  // for exact matching, bounded to this slice's two local HTTP addresses.
  // Forwarded headers must never authorize another origin or protocol.
  const host = request.headers.get("host") ?? new URL(request.url).host;
  if (!["127.0.0.1:3000", "localhost:3000"].includes(host) || (origin && origin !== `http://${host}`)) {
    return error(403,"INVALID_ORIGIN","Use this page to submit the diagnostic.");
  }
  if (!request.headers.get("content-type")?.startsWith("application/json")) return error(415,"INVALID_REQUEST","Use a JSON diagnostic request.");
  const reader = request.body?.getReader();
  if (!reader) return error(400,"INVALID_REQUEST","Choose success or failure.");
  let text = "";
  let total = 0;
  const decoder = new TextDecoder();
  try {
    while (true) {
      const {value, done} = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > 512) {
        await reader.cancel();
        return error(413,"INVALID_REQUEST","Diagnostic request is too large.");
      }
      text += decoder.decode(value, {stream:true});
    }
    text += decoder.decode();
    return proxyRequest("diagnostics","POST",JSON.parse(text));
  } catch {
    return error(400,"INVALID_REQUEST","Choose success or failure.");
  }
}
