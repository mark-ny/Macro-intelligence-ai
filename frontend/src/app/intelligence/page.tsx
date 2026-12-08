import {api} from "@/lib/apiClient";
import LearningHealth from "./LearningHealth";

export default async function IntelligencePage(){
 const [macro,gold,nq,agents]=await Promise.all([api.intelligenceMacro(),api.intelligenceICT("XAUUSD"),api.intelligenceICT("NQ"),api.intelligenceAgents("XAUUSD")]);
 return <div className="space-y-5">
 <h1 className="font-display text-2xl text-ink">Intelligence lab</h1>
 <LearningHealth/>
 <p className="text-sm text-muted">Research only. QQQ is the Nasdaq proxy; no overnight futures observations are fabricated.</p>
 <section className="rounded border border-border bg-panel p-4"><h2 className="font-display text-lg">Central bank divergence</h2>
 {macro ? <><p className="text-sm">Fed midpoint: {macro.fed_target_midpoint?.value ?? "Unavailable"}% · {macro.fed_target_midpoint?.as_of}</p>
 {macro.policy.map(p=><p key={p.name} className="text-sm mt-2">{p.name}: {p.observation?.value ?? "—"}% · Fed spread {p.fed_spread_pp ?? "—"} pp · {p.observation?.as_of ?? "No observation"}</p>)}
 <h2 className="mt-4 font-display text-lg">Net liquidity proxy</h2>
 {macro.liquidity.slice(-6).map(l=><p className="text-sm" key={l.date}>{l.date}: {l.usd_billions.toLocaleString()} USD bn</p>)}
 <h2 className="mt-4 font-display text-lg">Economic surprises</h2>
 {!macro.surprises.length && <p className="text-sm text-muted">No sourced pre-release expectations recorded.</p>}
 {macro.surprises.map(s=><div key={s.id} className="mt-2 border-t border-border pt-2 text-sm"><p>{s.event_name} · {s.release_at.slice(0,10)} · {s.unit}</p><p>Expected {s.expected} · Actual {s.actual ?? "Pending"} · Surprise {s.surprise ?? "—"}</p><p className="text-xs text-muted">Source: {s.expectation_source} / {s.actual_source ?? "Pending"}</p></div>)}
 <p className="mt-3 text-xs text-muted">{macro.methodology}</p></>:<p className="text-muted">Macro context unavailable.</p>}</section>
 {[["Gold",gold],["Nasdaq proxy",nq]].map(([label,value])=>{const v=typeof value==="string"?null:value;return <section key={String(label)} className="rounded border border-border bg-panel p-4">
 <h2 className="font-display text-lg">{String(label)} advanced ICT</h2>
 {!v?<p className="text-muted">Unavailable</p>:<><p className="text-xs text-muted">Daily: {v.daily_as_of ?? "Missing"} · Intraday: {v.intraday_as_of ?? "Missing"}</p>
 <h3 className="mt-3 text-sm font-medium">Nearest unswept liquidity</h3>{v.liquidity.map((l,i)=><p key={i} className="text-sm">{l.side}: {l.level} · {l.distance_pct}% · {l.date}</p>)}
 {Object.entries(v.daily_patterns).map(([name,rows])=><div key={name} className="mt-3"><h3 className="capitalize text-sm">{name.replace(/_/g," ")}</h3>{!rows.length?<p className="text-xs text-muted">No candidates</p>:rows.slice(-4).map((r,i)=><p className="text-xs text-muted" key={i}>{Object.entries(r).map(([k,x])=>k+": "+x).join(" · ")}</p>)}</div>)}
 {Object.entries(v.intraday_patterns).map(([name,rows])=><div key={"intraday-"+name} className="mt-3"><h3 className="capitalize text-sm">Intraday {name.replace(/_/g," ")}</h3>{!rows.length?<p className="text-xs text-muted">No candidates in contiguous bars</p>:rows.slice(-4).map((r,i)=><p className="text-xs text-muted" key={i}>{Object.entries(r).map(([k,x])=>k+": "+x).join(" · ")}</p>)}</div>)}
 <h3 className="mt-3 text-sm">15-minute kill-zone coverage (New York time)</h3>{v.sessions.slice(0,8).map(s=><p key={s.date+s.name} className="text-xs">{s.date} {s.name}: {s.state} ({s.bars}/{s.expected}) {s.high!=null?`H ${s.high} / L ${s.low}`:""}</p>)}
 <h3 className="mt-3 text-sm">Power of Three research</h3>{!v.power_of_three.length?<p className="text-xs text-muted">No fully covered session sequence.</p>:v.power_of_three.map(p=><p className="text-xs" key={p.date}>{p.date} · {p.pattern}</p>)}
 <p className="mt-3 text-xs text-muted">{v.methodology}</p></>}</section>})}
 <section className="rounded border border-border bg-panel p-4"><h2 className="font-display text-lg">Specialist research agents — Gold</h2><pre className="overflow-x-auto whitespace-pre-wrap text-xs text-muted">{agents?JSON.stringify(agents,null,2):"Unavailable"}</pre></section>
 </div>
}
