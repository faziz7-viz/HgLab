import { ResearchProvider } from "../../components/research-context";
import { ResearchShell } from "../../components/research-shell";
export default function ResearchLayout({children}:{children:React.ReactNode}) {
  return <ResearchProvider><ResearchShell>{children}</ResearchShell></ResearchProvider>;
}
