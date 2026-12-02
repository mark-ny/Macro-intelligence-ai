import {api,type IctWorkspace} from "@/lib/apiClient";
import {PriceChart} from "./PriceChart";
const num=(v:number|null|undefined)=>v==null?"—":v.toLocaleString(undefined,{maximumFractionDigits:3});
const pretty=(s:string)=>s.replace(/_/g," ");
function Workspace({w,label}:{w:IctWorkspace|null;label:string}){
 return <section className="space-y-4 rounded border border-border bg-panel p-4">
 <h2 className="font-display text-xl">{label}</h2>
 {!w?<p className="text-sm text-muted">Workspace unavailable.</p>:<>
 <div className="grid gap-3 sm:grid-cols-3">{[["Primary bias",w.primary_bias],["Setup grade",w.setup.grade+" · "+w.setup.score+"/100"],["Observation",w.as_of??"—"]].map(([a,b])=><div key={a} className="rounded border border-border p-3"><p className="text-xs text-muted">{a}</p><p className="text-lg capitalize">{b}</p></div>)}</div>
 <PriceChart data={w}/>
 <div className="grid gap-4 xl:grid-cols-2">
 <div className="rounded border border-border p-3"><h3 className="font-medium">Draw on liquidity</h3><div className="mt-2 space-y-2">{w.targets.length?w.targets.map((t,i)=><p key={i} className="text-xs">{num(t.level)} · {pretty(t.side)} · {t.classification} · {t.distance_pct}% away · rank {t.rank_score}</p>):<p className="text-xs text-muted">No mapped unswept targets.</p>}</div><h3 className="mt-4 font-medium">Dealing ranges</h3>{w.ranges.map(r=><p key={r.name} className="mt-1 text-xs">{r.name}: {num(r.low)}–{num(r.high)} · EQ {num(r.equilibrium)} · {r.location}</p>)}<h3 className="mt-4 font-medium">Setup checks</h3>{Object.entries(w.setup.checks).map(([k,v])=><p key={k} className="mt-1 text-xs">{v?"✓":"—"} {pretty(k)}</p>)}<p className="mt-2 text-xs text-muted">Close invalidation: {num(w.setup.invalidation)}</p></div>
 <div className="rounded border border-border p-3"><h3 className="font-medium">Confirmed structure / displacement</h3>{w.structure.slice(-6).reverse().map((s,i)=><p key={i} className="mt-2 text-xs">{s.date} · {s.kind} · {s.side>0?"bullish":"bearish"} · level {num(s.level)} · displacement {s.displacement?.strong?"strong":"not strong"} {s.displacement?num(s.displacement.body_to_prior_range)+"×":""}</p>)}<h3 className="mt-4 font-medium">Paired-price divergence</h3><p className="text-xs text-muted">{w.smt.peer} · {pretty(w.smt.state)} · {w.smt.as_of??"—"}</p>{w.smt.events.slice(-4).reverse().map((s,i)=><p key={i} className="mt-1 text-xs">{s.date} · {pretty(s.direction)} · {s.breaking_instrument}</p>)}</div>
 <div className="rounded border border-border p-3"><h3 className="font-medium">Opening levels & gaps</h3>{w.opening.opens.map(o=><p key={o.period} className="mt-2 text-xs">{o.period} open {num(o.open)} · return {o.return_pct}%</p>)}{w.opening.gaps.slice(-5).reverse().map((g,i)=><p key={i} className="mt-1 text-xs">{g.date} · {pretty(g.kind)} · {num(g.low)}–{num(g.high)} · CE {num(g.mid)}</p>)}<p className="mt-2 text-xs text-muted">{w.opening.methodology}</p></div>
 <div className="rounded border border-border p-3"><h3 className="font-medium">Session coverage / Power of Three</h3>{w.sessions.slice(0,8).map((s,i)=><p key={i} className="mt-1 text-xs">{s.date} · {pretty(s.name)} · {s.state} {s.bars}/{s.expected}</p>)}{w.power_of_three.length?w.power_of_three.map((p,i)=><p key={i} className="mt-2 text-xs">{p.date} · {p.pattern}</p>):<p className="mt-2 text-xs text-muted">No complete qualifying sequence.</p>}</div>
 </div>
 <div className="overflow-x-auto"><h3 className="mb-2 font-medium">PD arrays & lifecycle</h3><table className="w-full text-left text-xs"><thead><tr>{["Date","Array","Side","Zone","Midpoint","Status","Grade"].map(h=><th key={h} className="p-2">{h}</th>)}</tr></thead><tbody>{w.zones.slice().reverse().map((z,i)=><tr key={i} className="border-t border-border"><td className="p-2">{z.date}</td><td>{pretty(z.kind)}</td><td>{z.side>0?"bullish":"bearish"}</td><td>{num(z.low)}–{num(z.high)}</td><td>{num(z.mid)}</td><td>{pretty(z.status)}</td><td>{z.quality_score??"—"}</td></tr>)}</tbody></table></div>
 <p className="text-xs text-muted">{w.methodology}</p></>}
 </section>
}
export default async function Page(){
 const [gold,nq]=await Promise.all([api.ictWorkspace("XAUUSD"),api.ictWorkspace("NQ")]);
 return <div className="space-y-5"><header><h1 className="font-display text-2xl">Advanced ICT workspace</h1><p className="mt-1 text-sm text-muted">Causal market structure, ranked liquidity, price arrays and session evidence. Price action first; research only.</p></header><Workspace w={gold} label="Gold · XAU/USD"/><Workspace w={nq} label="Nasdaq · QQQ proxy"/></div>
}
