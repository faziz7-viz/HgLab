import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {title:"Human Genetics Evidence Lab",description:"A local, illustrative walkthrough of a source-grounded evidence workspace."};
export default function RootLayout({children}: Readonly<{children:React.ReactNode}>) {
  return <html lang="en"><body>{children}</body></html>;
}
