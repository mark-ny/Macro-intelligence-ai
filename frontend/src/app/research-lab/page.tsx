import {api} from "@/lib/apiClient";
import {Scenario} from "./Scenario";

export default async function ResearchLab(){
 const [gold,nq,paper]=await Promise.all([api.adaptiveModel("XAUUSD"),api.adaptiveModel("NQ"),api.paperPortfolio()]);
 return <div className="space-y-5"><h1 className="font-display text-2xl text-ink">Research and paper portfolio</h1>
 <p className="text-sm text-muted">Experimental price-only supervised learning, not calibrated forecasts or autonomous trading. No orders are sent.</p>
 <Scenario/>
 {[gold,nq].map((m,i)=><section key={i} className="rounded border border-border bg-panel p-4"><h2 className="font-display text-lg">{i===0?"Gold":"Nasdaq proxy"} walk-forward model</h2>
 {!m?<p className="text-sm text-muted">No trained model snapshot yet.</p>:<><p className="text-sm">Candidate: {m.forecast} · Model output {Math.round(m.probability*100)}% (uncalibrated)</p>
 <p className="text-xs text-muted">Data: {m.observation_date} · Trained: {m.run_date} · Training rows: {m.training_samples}</p>
 <p className="mt-2 text-sm">Out-of-sample windows {m.metrics.evaluated} · Directional accuracy {m.metrics.directional_accuracy===null?"—":(m.metrics.directional_accuracy*100).toFixed(1)+"%"}</p>
 <p className="text-sm">Mean net return {m.metrics.mean_net_return_pct ?? "—"}% · Momentum baseline {m.metrics.baseline_mean_net_return_pct ?? "—"}%</p>
 <p className="mt-2 text-xs text-muted">{m.metrics.methodology}</p></>}</section>)}
 <section className="rounded border border-border bg-panel p-4"><h2 className="font-display text-lg">Shared simulated portfolio</h2><a href={`${process.env.NEXT_PUBLIC_API_URL??"http://localhost:8000"}/api/lab/paper/report.csv`} className="text-xs text-gold underline">Download recent positions (CSV)</a>
 {!paper?<p className="text-muted">Portfolio unavailable.</p>:<><p className="text-sm">Starting cash: ${paper.starting_cash.toLocaleString()} · Realized equity: ${paper.realized_equity.toLocaleString()} · Reserved: ${paper.reserved_notional.toLocaleString()}</p><p className="text-sm">Closed positions: {paper.closed_count} · Realized P/L: ${paper.realized_pnl.toLocaleString()}</p>
 <p className="text-xs text-muted">{paper.methodology}</p><div className="mt-3 overflow-x-auto"><table className="w-full text-left text-xs"><thead><tr>{["Asset","Side","State","Entry","Exit","Net P/L"].map(h=><th key={h} className="p-2">{h}</th>)}</tr></thead><tbody>{paper.positions.map(p=><tr key={p.id} className="border-t border-border"><td className="p-2">{p.asset}</td><td>{p.direction}</td><td>{p.status}</td><td>{p.entry_date ?? "—"}</td><td>{p.exit_date ?? "—"}</td><td>{p.net_pnl_usd ?? "—"}</td></tr>)}</tbody></table></div></>}</section></div>
}
