"use client";

import { useEffect, useState } from "react";

type SavedRequest = {request_id:string;trace_id:string;status:"succeeded"|"failed";trace_delivery_status:"disabled"|"pending"|"submitted"|"failed";created_at:string;message:string};
type Ready = {status:string;database:string;tracing:string};

export default function DiagnosticsPage() {
  const [ready,setReady] = useState<Ready | null>(null);
  const [busy,setBusy] = useState(false);
  const [result,setResult] = useState<SavedRequest | null>(null);
  const [notice,setNotice] = useState("Checking the local API…");
  const [saved,setSaved] = useState(false);

  async function refresh() {
    try {
      const response = await fetch("/api/ready", {cache:"no-store"});
      const data = await response.json();
      if (!data.database) throw new Error();
      setReady(data);
      setNotice(data.database === "available" ? "The local database is ready for a test request." : "The database is unavailable. Start it, then check again.");
    } catch {
      setReady(null);
      setNotice("The API is unavailable. Follow the README to start it, then check again.");
    }
  }
  useEffect(() => { void refresh(); }, []);

  async function run(mode:"success"|"failure") {
    setBusy(true); setResult(null); setSaved(false);
    setNotice(mode === "success" ? "Saving a successful test request…" : "Running the controlled failure…");
    try {
      const response = await fetch("/api/diagnostics", {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({mode})});
      const data = await response.json();
      if (!data.status || !data.trace_id) { setNotice(data.message || "The request could not be completed."); return; }
      setResult(data);
      const read = await fetch(`/api/diagnostics/${data.request_id}`, {cache:"no-store"});
      const stored = await read.json();
      const matched = read.ok && stored.request_id === data.request_id && stored.status === data.status;
      setSaved(matched);
      setNotice(matched ? "The result was saved and read back from PostgreSQL." : "The response arrived, but the saved record could not be confirmed.");
    } catch {
      setNotice("The local connection failed. Check the services and try again.");
    } finally { setBusy(false); }
  }

  return <main className="diagnostic-main"><a href="/library">← Back to the example Library</a>
    <header><span className="brand">Human Genetics Evidence Lab</span><span className="badge">M01 · Local connection</span></header>
    <section className="intro"><p className="eyebrow">One small working step</p><h1>Follow a request.</h1><p className="lead">Send a test to the API, save its result, and inspect its identifiers. This milestone checks the plumbing before we work with research evidence.</p></section>
    <section className="panel" aria-labelledby="connection-title">
      <div className="row"><h2 id="connection-title">Local connection</h2><button className="quiet" onClick={refresh} disabled={busy}>Check again</button></div>
      <dl className="connection"><div><dt>Database</dt><dd>{ready?.database ?? "Not connected"}</dd></div><div><dt>Cloud tracing</dt><dd>{ready?.tracing === "configured" ? "Configured · not yet verified" : "Disabled"}</dd></div></dl>
      <p className="help">A controlled failure is intentional. Its record should still be saved so we can see what happened.</p>
      <div className="actions"><button onClick={() => run("success")} disabled={busy || ready?.database !== "available"}>Run success check</button><button className="secondary" onClick={() => run("failure")} disabled={busy || ready?.database !== "available"}>Run controlled failure</button></div>
      <p role="status" aria-live="polite" className="notice">{notice}</p>
    </section>
    {result && <section className="panel" aria-labelledby="result-title"><div className="row"><h2 id="result-title">Latest request</h2><span className="badge">{result.status === "succeeded" ? "Succeeded" : "Expected failure"}</span></div><p>{result.message}</p><dl className="identifiers"><dt>Request ID</dt><dd><code>{result.request_id}</code></dd><dt>Trace ID</dt><dd><code>{result.trace_id}</code></dd><dt>Storage check</dt><dd>{saved ? "Saved and read back" : "Not confirmed"}</dd><dt>Trace delivery</dt><dd>{result.trace_delivery_status === "disabled" ? "Disabled — this ID is local only" : result.trace_delivery_status === "pending" ? "Unconfirmed — inspect the local audit log and LangSmith" : result.trace_delivery_status === "submitted" ? "Submitted — confirm in LangSmith" : "Failed — local record retained"}</dd></dl></section>}
    <aside><h2>What this proves</h2><p>A saved request proves the page, API, and database can communicate. A trace records the work done for that request. Live LangSmith verification is a separate check and stays pending while cloud tracing is disabled.</p><p>No papers or model-generated answers are involved yet.</p></aside>
    <footer>M01 only. The four research screens belong to a later, separately approved milestone.</footer>
  </main>;
}
