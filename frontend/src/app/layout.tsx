import type { Metadata, Viewport } from "next";

import { WorkspaceShell } from "@/components/layout/WorkspaceShell";
import { Topbar } from "@/components/layout/Topbar";
import { DashboardAutoRefresh } from "@/components/layout/DashboardAutoRefresh";
import { ChatWidget } from "@/components/chat/ChatWidget";

import "./globals.css";

export const metadata: Metadata = {
  title: "Macro Intelligence AI",
  description: "Institutional-grade macro intelligence for Gold (XAU/USD) and Nasdaq (NQ).",
};

// Explicit, rather than relying on the Next.js default, so the app never
// renders desktop-width on a phone browser while this ships.
export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: "#000000",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" data-theme="dark" style={{background:"#000",color:"#fff"}}>
      <head>
        <style>{`html, body { background: #000000 !important; color: #ffffff; }`}</style>
        <link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:ital,opsz,wght@0,14..32,100..900&family=Instrument+Serif:ital@1&display=swap" />
      </head>
      <body style={{background:"#000",color:"#fff"}} className="overflow-x-hidden font-sans antialiased">
        <WorkspaceShell topbar={<Topbar />}>{children}</WorkspaceShell>
        <DashboardAutoRefresh />
        <ChatWidget />
      </body>
    </html>
  );
}
