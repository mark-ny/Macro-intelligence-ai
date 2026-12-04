"use client";
import {useEffect,useTransition} from "react";
import {usePathname,useRouter} from "next/navigation";

// Read-only server-rendered dashboards only. The terminals have their own
// more frequent subscriptions. Never refresh auth, settings or chat forms.
const PATHS=new Set(["/overview","/macro-analysis","/treasury","/rates","/dxy","/news","/ict-workspace","/top-down","/ict","/ipda","/research-desk","/ai-decision","/intelligence","/academy","/continuous-learning","/intraday-research","/institutional","/history","/strategy-lab","/research-lab","/market-replay","/performance","/notifications"]);
export function DashboardAutoRefresh(){
 const router=useRouter(),pathname=usePathname();
 const [pending,startTransition]=useTransition();
 useEffect(()=>{
  if(!PATHS.has(pathname??""))return;
  const refresh=()=>{if(!document.hidden&&!pending)startTransition(()=>router.refresh())};
  const timer=setInterval(refresh,120000);
  document.addEventListener("visibilitychange",refresh);
  return()=>{clearInterval(timer);document.removeEventListener("visibilitychange",refresh)};
 },[pathname,pending,router]);
 return null;
}
