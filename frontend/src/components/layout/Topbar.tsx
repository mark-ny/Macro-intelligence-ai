import {api} from "@/lib/apiClient";
import {CommandPalette} from "./CommandPalette";
import {Activity,ShieldCheck,AlertCircle} from "lucide-react";
export async function Topbar(){
 const health=await api.health();const connected=health?.status==="ok";
 return <header className="workspace-topbar flex h-[72px] shrink-0 items-center justify-between gap-2 border-b border-border bg-panel/90 px-3 pl-16 sm:px-5 sm:pl-16 lg:pl-5">
 <div className="flex min-w-0 items-center gap-3"><div className="hidden rounded-lg border border-border bg-bg/60 p-2 text-gold sm:block"><Activity size={17}/></div><div className="min-w-0"><p className="truncate text-xs font-semibold sm:text-sm">Market intelligence</p><div className="flex items-center gap-1.5 text-[10px] text-muted"><span className={"h-1.5 w-1.5 rounded-full "+(connected?"bg-positive":"bg-negative")}/><span className="truncate">{connected?"Backend connected":"Backend unavailable"}</span></div></div></div>
 <div className="flex shrink-0 items-center gap-2"><CommandPalette/><span title="Research only — no broker execution" className="hidden items-center gap-1.5 rounded-lg border border-border px-2.5 py-2 text-[10px] font-medium text-muted sm:flex">{connected?<ShieldCheck size={14} className="text-positive"/>:<AlertCircle size={14} className="text-negative"/>}Research mode</span></div>
 </header>
}
