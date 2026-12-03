"use client";
import Link from "next/link";
import {usePathname} from "next/navigation";
import {LockKeyhole,ChevronRight} from "lucide-react";
import {findWorkspace} from "@/lib/workspaces";

export function WorkspaceTabs(){
 const match=findWorkspace(usePathname());
 if(!match||match.workspace.tabs.length<2)return null;
 const {workspace,tab:current}=match;
 return <div className="border-b border-border bg-panel/40 px-4 pt-3 sm:px-6">
   <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-muted">
     <span className="font-medium text-ink">{workspace.label}</span>
     <ChevronRight size={12} aria-hidden="true"/>
     <span>{current.label}</span>
   </div>
   <p className="mt-1 text-xs text-muted">{workspace.description}</p>
   <nav aria-label={workspace.label+" sections"} className="mt-3 flex max-w-full flex-wrap items-stretch gap-x-1 gap-y-1">
     {workspace.tabs.map(tab=>{
       const active=current.href===tab.href;
       return <Link key={tab.href} href={tab.href} aria-current={active?"page":undefined} className={"flex min-h-10 items-center gap-1.5 rounded-t-lg border-b-2 px-3 py-2 text-xs font-medium transition-colors "+(active?"border-gold bg-gold/10 text-gold":"border-transparent text-muted hover:bg-bg/60 hover:text-ink")}>
         {tab.label}{tab.restricted&&<LockKeyhole size={11} aria-label="Administrator access required"/>}
       </Link>
     })}
   </nav>
 </div>;
}
