"use client";

import {BarChart3,Bell,BrainCircuit,CandlestickChart,Landmark,LayoutDashboard,Menu,Settings,Telescope,X} from "lucide-react";
import type {LucideIcon} from "lucide-react";
import {WORKSPACES,findWorkspace} from "@/lib/workspaces";
import Link from "next/link";
import { usePathname } from "next/navigation";

import { useNav } from "@/components/layout/NavContext";
import { AccountStatus } from "@/components/layout/AccountStatus";

const ICONS:Record<string,LucideIcon>={
 terminal:LayoutDashboard,macro:Landmark,ict:CandlestickChart,research:Telescope,learning:BrainCircuit,strategy:BarChart3,notifications:Bell,settings:Settings
};
export function Sidebar() {
  const activeWorkspace=findWorkspace(usePathname())?.workspace.id;
  const { open, setOpen } = useNav();

  return (
    <>
      {/* Mobile menu toggle — lives here (not in Topbar) so this button and
          the drawer it controls are compiled as one client component
          instead of two separate files crossing a nested server/client
          boundary. Fixed-positioned to sit visually inside the top bar. */}
      <button
        type="button"
        onClick={() => setOpen(!open)}
        aria-label={open ? "Close navigation menu" : "Open navigation menu"}
        aria-expanded={open}
        className="fixed left-4 top-4 z-50 flex h-9 w-9 items-center justify-center rounded text-ink hover:bg-white/5 lg:hidden"
      >
        {open ? <X size={20} aria-hidden="true" /> : <Menu size={20} aria-hidden="true" />}
      </button>

      {/* Backdrop — mobile only, closes the drawer on tap outside it */}
      {open && (
        <div
          className="fixed inset-0 z-30 bg-black/60 lg:hidden"
          onClick={() => setOpen(false)}
          aria-hidden="true"
        />
      )}

      <nav aria-label="Main navigation"
        className={`fixed inset-y-0 left-0 z-40 flex w-56 shrink-0 flex-col border-r border-border bg-panel transition-transform duration-200 ease-out lg:static lg:translate-x-0 ${
          open ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        <div className="flex items-center gap-2 border-b border-border px-5 py-5">
          <svg width="22" height="22" viewBox="0 0 22 22" aria-hidden="true">
            <polyline
              points="1,16 6,10 10,13 15,5 21,8"
              fill="none"
              stroke="rgb(var(--color-gold))"
              strokeWidth="1.6"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
          <span className="font-display text-[15px] font-medium leading-tight text-ink">
            Macro Intelligence AI
          </span>
        </div>

        <div className="flex-1 overflow-y-auto px-3 py-4">
          {["workspace","utility"].map(section=>(
            <div key={section} className={section==="utility"?"mt-6 border-t border-border pt-4":""}>
              <p className="mb-2 px-3 text-[10px] font-semibold uppercase tracking-[.16em] text-muted">{section==="workspace"?"Workspaces":"System"}</p>
              <ul className="space-y-1">
                {WORKSPACES.filter(w=>w.section===section).map(w=>{
                  const Icon=ICONS[w.id]??LayoutDashboard;
                  const active=activeWorkspace===w.id;
                  return <li key={w.id}>
                    <Link href={w.href} onClick={()=>setOpen(false)} aria-current={active?"location":undefined}
                      className={`flex min-h-11 items-center gap-3 rounded-lg border-l-2 px-3 py-2.5 text-sm font-medium transition-colors ${active?"border-gold bg-gold/10 text-gold":"border-transparent text-muted hover:bg-white/5 hover:text-ink"}`}>
                      <Icon size={17} aria-hidden="true"/><span>{w.label}</span>
                    </Link>
                  </li>;
                })}
              </ul>
            </div>
          ))}
        </div>

        <AccountStatus />
      </nav>
    </>
  );
}
