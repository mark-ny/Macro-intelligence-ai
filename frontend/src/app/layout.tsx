import type { Metadata, Viewport } from "next";

import { WorkspaceShell } from "@/components/layout/WorkspaceShell";
import { Topbar } from "@/components/layout/Topbar";
import { DashboardAutoRefresh } from "@/components/layout/DashboardAutoRefresh";
import { ChatWidget } from "@/components/chat/ChatWidget";
import { THEME_INIT_SCRIPT } from "@/lib/theme";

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
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <head>
        {/* Runs before hydration to set data-theme from localStorage,
            avoiding a flash of the default (dark) theme for users who
            picked light. See src/lib/theme.ts. */}
        <script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
      </head>
      <body className="overflow-x-hidden font-sans antialiased">
        <WorkspaceShell topbar={<Topbar />}>{children}</WorkspaceShell>
        <DashboardAutoRefresh />
        <ChatWidget />
      </body>
    </html>
  );
}
