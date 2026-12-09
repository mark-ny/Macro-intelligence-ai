import GoldLearningReview from "./GoldLearningReview";
type Health={gold_review?:Parameters<typeof GoldLearningReview>[0]["review"];checked_at:string; methodology:string; strategy_comparison:{candidate:string;matched:number;state:string;development_edge_r:number|null;holdout_edge_r:number|null}[]; assets:{asset:string;last_run:string|null;runs_by_day:Record<string,number>;models:{version:string;run_date:string;training_samples:number;validation_samples:number;calibration_eligible:boolean|null;brier:number|null;base_brier:number|null}[];evaluation:{sample:number;wins:number;losses:number;pending:number;win_rate:number|null;drift:string;loss_patterns:Record<string,number>};cohorts:{version:string;state:string;frozen_at:string}[]}[]};
async function load():Promise<Health|null>{
 try{const r=await fetch((process.env.NEXT_PUBLIC_API_URL??"http://localhost:8000")+"/api/lab/learning-health",{next:{revalidate:120}});return r.ok?await r.json():null;}catch{return null;}
}
export default async function LearningHealth(){
 const h=await load();
 return <section className="rounded border border-border bg-panel p-4 space-y-3"><h2 className="font-display text-lg">Daily learning health</h2>
 {!h?<p className="text-sm text-muted">Learning data unavailable; no success assumed.</p>:<><p className="text-xs text-muted">Checked {h.checked_at} · Research only</p>
 <div className="grid gap-3 md:grid-cols-2">{h.assets.map(a=><article key={a.asset} className="rounded border border-border p-3 space-y-2">
 <h3 className="font-medium">{a.asset==="NQ"?"Nasdaq proxy (QQQ)":"Gold"}</h3><p className="text-xs">Last model run: {a.last_run??"Unavailable"}</p>
 <div className="flex flex-wrap gap-2">{Object.entries(a.runs_by_day).sort().map(([d,n])=><span className="rounded border border-border p-1 text-xs" key={d}>{d.slice(5)}: {n}</span>)}</div>
 <p className="text-sm">ICT outcomes: {a.evaluation.win_rate===null?"Unavailable":(100*a.evaluation.win_rate).toFixed(1)+"%"} · {a.evaluation.wins} wins / {a.evaluation.losses} losses · {a.evaluation.pending} pending</p>
 <p className="text-xs">Deterioration: {a.evaluation.drift.replace(/_/g," ")}</p>
 <p className="text-xs">Loss patterns: {Object.entries(a.evaluation.loss_patterns).map(([k,n])=>k+": "+n).join(" · ")||"None recorded"}</p>
 {a.models.map(m=><div key={m.version} className="border-t border-border pt-1 text-xs"><p>{m.version} · {m.run_date}</p><p>{m.training_samples} training / {m.validation_samples} validation{m.calibration_eligible===null?"":m.calibration_eligible?" · historical gate passed":" · calibration failed; review"}</p></div>)}
 {a.cohorts.map(c=><p key={c.version} className="text-xs text-muted">{c.version}: {c.state.replace(/_/g," ")} · frozen {c.frozen_at.slice(0,10)}</p>)}</article>)}</div><GoldLearningReview review={h.gold_review}/><h3 className="text-sm font-medium">Matched strategy research</h3>{h.strategy_comparison.map(s=><p className="text-xs" key={s.candidate}>{s.candidate}: {s.state.replace(/_/g," ")} · {s.matched} matched positions · held-out edge {s.holdout_edge_r??"Unavailable"} R</p>)}<p className="text-xs text-muted">Historical matched diagnostics only; no automatic promotion.</p><p className="text-xs text-muted">{h.methodology}</p></>}
 </section>
}
