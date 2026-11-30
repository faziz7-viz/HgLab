"use client";
import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { BriefWorkspace } from "../../../components/brief-workspace";
import { IllustrativeBrief } from "../../../components/illustrative-brief";
import { PageHeading } from "../../../components/screen-tools";
import { researchBanner } from "../../../lib/retrieval-presentation";

function Content() {
  const params = useSearchParams();
  const example = researchBanner("/brief", { example: true });
  return <>
    <BriefWorkspace/>
    <details className="illustrative-workspace" id="brief-walkthrough" open={params.get("example") === "1"}>
      <summary>Example brief walkthrough</summary>
      <div className="research-banner">
        <span className="research-dot" aria-hidden="true"/>
        <strong>{example.title}</strong>
        <span>{example.detail}</span>
      </div>
      <IllustrativeBrief/>
    </details>
  </>;
}

export default function BriefPage() {
  return <>
    <PageHeading title="Trace every claim" description="Review the saved brief, follow its citations, and check what you can export."/>
    <Suspense fallback={<p role="status">Loading the saved brief…</p>}><Content/></Suspense>
  </>;
}
