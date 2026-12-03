import {api,type AcademyReport,type AcademyExperimentSummary} from "@/lib/apiClient";
import Link from "next/link";
const fmt=(v:number|null|undefined)=>v==null?"—":v.toLocaleString(undefined,{maximumFractionDigits:3});
const names:Record<string,string>={structure_target_v1:"Structure to liquidity",scaled_exit_v1:"Scaled exit",displacement_v1:"Displacement"};
function Row({label,r}:{label:string;r:AcademyExperimentSummary}){
 return <tr className="border-t border-border"><td className="p-2">{label}</td><td>{r.closed}</td><td>{r.wins}/{r.losses}</td><td>{fmt(r.net_pnl_usd)}</td><td>{fmt(r.realized_drawdown_pct)}%</td><td>{fmt(r.profit_factor)}</td><td>{r.unresolved}</td></tr>
}
function Academy({data,label}:{data:AcademyReport|null;label:string}){
 const e=data?.snapshot?.metrics;
 return <section className="space-y-4 rounded border border-border bg-panel p-4">
 <div className="flex flex-wrap items-center justify-between gap-2"><h2 className="font-display text-xl">{label}</h2><span className="text-sm text-gold">{data?data.completed_levels+"/10 gates passed":"Unavailable"}</span></div>
 {!data?<p className="text-sm text-muted">Academy data unavailable.</p>:<>
 <div className="h-2 overflow-hidden rounded bg-bg"><div className="h-full bg-gold" style={{width:data.completed_levels*10+"%"}}/></div>
 <div className="grid gap-3 md:grid-cols-2">{data.stages.map(s=><article key={s.level} className="rounded border border-border p-3"><div className="flex items-start justify-between gap-2"><h3 className="text-sm font-medium">Level {s.level} · {s.name}</h3><span className={s.status==="passed"?"text-xs text-positive":s.status==="locked"?"text-xs text-muted":"text-xs text-gold"}>{s.status.replace(/_/g," ")}</span></div><p className="mt-1 text-xs text-muted">{s.goal}</p><p className="mt-2 text-xs">{s.requirement}</p></article>)}</div>
 <h3 className="font-medium">Frozen historical experiment</h3>
 {!e?<p className="text-sm text-muted">Awaiting scheduled training. At least 800 validated daily bars are required.</p>:<>
 <p className="text-xs text-muted">Development: {e.training_bars} bars through {e.train_end} · Holdout: {e.holdout_bars} bars from {e.holdout_start} to {e.holdout_end}.</p>
 <div className="overflow-x-auto"><table className="w-full text-left text-xs"><thead><tr>{["Segment / strategy","Closed","Wins/losses","Net USD","Drawdown","Profit factor","Unresolved"].map(h=><th key={h} className="p-2">{h}</th>)}</tr></thead><tbody>{Object.entries(e.development).map(([s,r])=><Row key={s} label={names[s]??s} r={r}/>)}{e.holdout&&<Row label="Frozen holdout" r={e.holdout}/>}</tbody></table></div>
 <p className="text-sm">Frozen selection: {e.selected_strategy?(names[e.selected_strategy]??e.selected_strategy):"None met development gate"} · Holdout gate: {e.holdout_gate?"met":"not met"}</p><p className="text-xs text-muted">{e.methodology}</p></>}
 <div className="rounded border border-border p-3"><h3 className="text-sm font-medium">Prospective evidence & reinforcement learning</h3><p className="mt-2 text-xs">Forward windows {data.forward.non_overlapping}/{data.forward.minimum_windows} · {data.forward.status.replace(/_/g," ")} · Candidate {fmt(data.forward.candidate_mean_net_pct)}% · Baseline {fmt(data.forward.baseline_mean_net_pct)}%</p>{data.rl&&<p className="mt-2 text-xs text-muted">Experimental sequential RL: {data.rl.forecast} · historical net {fmt(data.rl.metrics.mean_net_return_pct)}% per step · baseline {fmt(data.rl.metrics.baseline_mean_net_return_pct)}%.</p>}<p className="mt-2 text-xs text-muted">No automatic live promotion. Independent forward validation is required.</p></div><p className="text-xs text-muted">{data.methodology}</p></>}
 </section>
}
export default async function Page(){
 const [gold,nq]=await Promise.all([api.academy("XAUUSD"),api.academy("NQ")]);
 return <div className="space-y-5"><header><h1 className="font-display text-2xl">AI Trading Academy</h1><p className="mt-1 text-sm text-muted">Evidence-gated curriculum, frozen price-only experiments and honest performance diagnostics.</p><Link href="/market-replay" className="mt-3 inline-block rounded border border-border px-3 py-2 text-xs text-gold">Open market replay →</Link></header><Academy data={gold} label="Gold · XAU/USD"/><Academy data={nq} label="Nasdaq · QQQ proxy"/><section className="rounded-xl border border-border bg-panel p-4"><h2 className="font-display text-lg">Native MT5 Gold academy</h2><p className="mt-1 text-xs text-muted">Independent broker dataset, spread-aware strategy research and prospective learning. Administrator access only; Nasdaq remains on the existing academy feed.</p><Link href="/gold-lab" className="mt-2 inline-block text-xs text-gold">Open Gold AI & demo lab →</Link></section></div>
}
