"use client";
import {useEffect,useRef} from "react";
import Link from "next/link";
import {usePathname} from "next/navigation";
import {LockKeyhole,ChevronRight} from "lucide-react";
import {findWorkspace} from "@/lib/workspaces";
export function WorkspaceTabs(){
 const path=usePathname();
 const tabs=useRef<HTMLElement>(null);
 useEffect(()=>{
  const strip=tabs.current;
  const active=strip?.querySelector<HTMLElement>('[aria-current="page"]');
  if(!strip||!active)return;
  const bounds=strip.getBoundingClientRect(),item=active.getBoundingClientRect();
  if(item.left<bounds.left||item.right>bounds.right)strip.scrollLeft+=item.left-bounds.left-(bounds.width-item.width)/2;
 },[path]);
 const match=findWorkspace(path);if(!match)return null;
 const {workspace,tab:current}=match;
 return <div className="workspace-tabs border-b border-border bg-panel/50 px-3 sm:px-5">
 <div className="flex min-w-0 items-center gap-1.5 py-2.5 text-[11px] text-muted"><span className="shrink-0">Workspace</span><ChevronRight size={12}/><span className="truncate">{workspace.label}</span><ChevronRight size={12}/><span className="truncate font-medium text-ink">{current.label}</span></div>
 {workspace.tabs.length>1&&<nav ref={tabs} aria-label={workspace.label+" sections"} className="flex max-w-full gap-1 overflow-x-auto pb-1.5">{workspace.tabs.map(tab=>{const active=current.href===tab.href;return <Link key={tab.href} href={tab.href} aria-current={active?"page":undefined} className={"flex min-h-11 shrink-0 lg:min-h-9 items-center gap-1.5 whitespace-nowrap rounded-md border px-3 py-2 text-xs font-medium "+(active?"border-gold/25 bg-gold/10 text-gold":"border-transparent text-muted hover:bg-bg hover:text-ink")}>{tab.label}{tab.restricted&&<LockKeyhole size={11} aria-label="Administrator access required"/>}</Link>})}</nav>}
 </div>
}
