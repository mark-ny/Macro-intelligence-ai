import type { Metadata, Viewport } from "next";

import { Sidebar } from "@/components/layout/Sidebar";
import { Topbar } from "@/components/layout/Topbar";
import { WorkspaceTabs } from "@/components/layout/WorkspaceTabs";
import { NavProvider } from "@/components/layout/NavContext";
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
        <NavProvider>
          <div className="flex min-h-screen bg-bg text-ink">
            <Sidebar />
            <div className="flex min-w-0 flex-1 flex-col">
              <Topbar />
              <WorkspaceTabs />
              <main className="min-w-0 flex-1 p-4 sm:p-6">{children}</main>
              <footer className="border-t border-border px-4 py-3 text-xs text-muted sm:px-6">
                Macro Intelligence AI — for informational and educational purposes only. Not financial advice.
              </footer>
            </div>
          </div>
        </NavProvider>
        <DashboardAutoRefresh />
        <ChatWidget />
      </body>
    </html>
  );
}
