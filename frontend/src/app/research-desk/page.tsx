import {api,type DeskReport} from "@/lib/apiClient";
function Desk({data,label}:{data:DeskReport|null;label:string}){
 const r=data?.latest?.report;
 return <section className="space-y-4 rounded border border-border bg-panel p-4"><h2 className="font-display text-xl">{label}</h2>
 {!r?<p className="text-sm text-muted">Awaiting the first scheduled report.</p>:<>
 <p className="text-xs text-muted">Observation {data?.latest?.observation_date} · Generated {data?.latest?.generated_at.slice(0,16).replace("T"," ")} UTC · Immutable daily snapshot</p>
 <div className="grid gap-3 sm:grid-cols-3">{[["Primary direction",r.primary_bias],["Desk thesis",r.bias],["Setup quality",r.setup_grade+" · "+r.setup_score+"/100"]].map(([k,v])=><div key={k} className="rounded border border-border p-3"><p className="text-xs text-muted">{k}</p><p className="text-lg capitalize">{v}</p></div>)}</div>
 <div className="rounded border border-border p-4"><h3 className="font-medium">Chief Market Strategist</h3><p className="mt-2 text-sm">{r.chief_strategist.scenario}</p><p className="mt-2 text-xs">Supporting evidence: {r.chief_strategist.support.join(" · ")||"None"}</p><p className="mt-2 text-xs">Conflicts: {r.chief_strategist.conflicts.join(" · ")||"None recorded"}</p><p className="mt-2 text-xs">Targets: {r.chief_strategist.targets.map(t=>t.level.toLocaleString()+" ("+t.distance_pct+"%)").join(" · ")||"None"} · Invalidation: {r.chief_strategist.invalidation??"—"}</p><p className="mt-2 text-xs text-muted">Model evidence: {r.chief_strategist.model_status}</p></div>
 <div className="grid gap-3 md:grid-cols-2">{r.specialists.map(s=><details key={s.name} className="rounded border border-border p-3"><summary className="cursor-pointer text-sm">{s.name} · {s.assessment.replace(/_/g," ")}</summary><p className="mt-2 text-xs text-muted">{s.role}</p><pre className="mt-2 max-h-56 overflow-auto whitespace-pre-wrap break-words text-xs">{JSON.stringify(s.evidence,null,2)}</pre></details>)}</div>
 <h3 className="font-medium">Report archive</h3>{data?.history.map(h=><p key={h.date} className="text-xs text-muted">{h.date} · {h.bias} · {h.grade}</p>)}<p className="text-xs text-muted">{r.mode}</p></>}
 </section>
}
export default async function Page(){
 const [gold,nq]=await Promise.all([api.researchDesk("XAUUSD"),api.researchDesk("NQ")]);
 return <div className="space-y-5"><header><h1 className="font-display text-2xl">Market research desk</h1><p className="mt-1 text-sm text-muted">Scheduled specialist analysis and chief strategist synthesis. No independent news direction or live execution.</p></header><Desk data={gold} label="Gold"/><Desk data={nq} label="Nasdaq proxy (QQQ)"/></div>
}
