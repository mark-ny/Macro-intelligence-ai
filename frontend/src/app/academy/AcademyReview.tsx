"use client";
import {useEffect,useState} from "react";
import {createClient} from "@/lib/supabase/client";
import {useRouter} from "next/navigation";
export default function AcademyReview({asset,ready}:{asset:"XAUUSD"|"NQ";ready:boolean}){
 const [admin,setAdmin]=useState(false),[note,setNote]=useState(""),[busy,setBusy]=useState(false),[message,setMessage]=useState("");
 const router=useRouter();
 useEffect(()=>{let active=true;void createClient().auth.getUser().then(({data})=>{if(active)setAdmin(data.user?.app_metadata?.macro_admin===true)});return()=>{active=false}},[]);
 if(!admin)return null;
 async function review(){
  setBusy(true);setMessage("");
  try{
   const {data:{session}}=await createClient().auth.getSession();
   if(!session)throw Error("Sign in again");
   const r=await fetch((process.env.NEXT_PUBLIC_API_URL??"http://localhost:8000")+"/api/lab/admin/academy/"+asset+"/review",{method:"POST",headers:{Authorization:"Bearer "+session.access_token,"Content-Type":"application/json"},body:JSON.stringify({note})});
   const d=await r.json();
   if(!r.ok)throw Error(typeof d.detail==="string"?d.detail:"Review failed");
   setMessage(d.state==="review_recorded"?"Independent evidence review saved. No production model was promoted.":"Review already recorded today.");router.refresh()
  }catch(e){setMessage(e instanceof Error?e.message:"Review unavailable")}finally{setBusy(false)}
 }
 return <div className="rounded border border-border p-3"><h3 className="text-sm font-medium">Independent reviewer</h3><p className="mt-1 text-xs text-muted">Review is a research-only decision. The server rechecks matured evidence before recording it.</p><textarea value={note} onChange={e=>setNote(e.target.value)} disabled={!ready||busy} placeholder="Record independent review findings (20–1,000 characters)" maxLength={1000} className="mt-2 w-full rounded border border-border bg-bg p-2 text-xs"/><button disabled={!ready||busy||note.trim().length<20} onClick={()=>void review()} className="mt-2 rounded border border-border px-3 py-2 text-xs text-gold disabled:opacity-40">Record independent review</button><p role="status" className="mt-1 text-xs text-muted">{ready?message:"Awaiting prior levels and matured positive forward evidence."}</p></div>
}
