"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { researchBanner } from "../lib/retrieval-presentation";
import { useResearch } from "./research-context";

const destinations = [
  ["/library", "Library"],
  ["/question", "Question"],
  ["/evidence", "Evidence"],
  ["/brief", "Brief"],
] as const;

export function ResearchShell({ children }: { children: ReactNode }) {
  const path = usePathname();
  const banner = researchBanner(path);
  const { dispatch } = useResearch();

  return <div className="research-shell">
    <a className="skip-link" href="#main-content">Skip to content</a>
    <header className="research-header">
      <Link className="research-brand" href="/library">
        <span className="brand-symbol" aria-hidden="true"/>
        <span>Human Genetics <span className="brand-subtitle">Evidence Lab</span></span>
      </Link>
      <nav className="research-nav" aria-label="Main navigation">
        {destinations.map(([href, label]) => <Link key={href} href={href} aria-current={path === href ? "page" : undefined}>{label}</Link>)}
      </nav>
      <span className="workspace-indicator">Local workspace</span>
    </header>
    <main id="main-content" className="research-main" tabIndex={-1}>
      <div className="research-banner">
        <span className="research-dot" aria-hidden="true"/>
        <strong>{banner.title}</strong>
        <span>{banner.detail}</span>
      </div>
      {children}
    </main>
    <footer className="research-footer">
      <Link href="/diagnostics">Check connection</Link>
      <details>
        <summary>Walkthrough tools</summary>
        <p>Example selections stay in this tab while you navigate. Refreshing the page resets them.</p>
        <button className="quiet" type="button" onClick={() => dispatch({ type: "reset" })}>Reset examples</button>
      </details>
    </footer>
  </div>;
}
