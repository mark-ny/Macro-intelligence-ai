import { api } from "@/lib/apiClient";

type PriceDetail = {
  model_version?:string; observation_date?:string|null;
  policy?:{guard?:string;coverage?:number;score?:number};
  structure?:{confirmed_at:string;broken_level:number;invalidation:number}|null;
  liquidity?:{targets?:{level:number;side:string;date:string;distance_pct:number}[];sweep?:{date:string;level:number}|null};
  timeframes?:Record<string,number|null>; intermarket?:{peer?:string;divergent?:boolean;as_of?:string};
  event_risk?:{state:string;count:number|null};
};
const DECISION_COLOR: Record<string, string> = {
  long: "text-positive",
  short: "text-negative",
  neutral: "text-muted",
};

export default async function AiDecisionPage() {
  const [gold, nasdaq, goldResearch, nasdaqResearch] = await Promise.all([
    api.aiDecision.latest("XAUUSD"),
    api.aiDecision.latest("NQ"),
    api.aiDecision.research("XAUUSD"),
    api.aiDecision.research("NQ"),
  ]);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-display text-2xl font-medium text-ink">AI decision engine</h1>
        <p className="mt-1 text-sm text-muted">
          Price action leads every directional decision. Macro and news provide context only. Confirmed market structure, liquidity and multi-timeframe evidence determine whether the engine takes a directional view or abstains. Not financial advice.
        </p>
      </div>

      <DecisionCard title="Gold (XAU/USD)" decision={gold} />
      <DecisionCard title="Nasdaq (QQQ proxy)" decision={nasdaq} />
      <ResearchCard title="Gold research" research={goldResearch} />
      <ResearchCard title="Nasdaq proxy research" research={nasdaqResearch} />
    </div>
  );
}

function DecisionCard({
  title,
  decision,
}: {
  title: string;
  decision: Awaited<ReturnType<typeof api.aiDecision.latest>>;
}) {
  return (
    <section className="rounded border border-border bg-panel p-5">
      <div className="flex items-center justify-between">
        <h2 className="font-display text-lg font-medium text-ink">{title}</h2>
        {decision && (
          <span className={`text-lg font-medium uppercase ${DECISION_COLOR[decision.decision]}`}>
            {decision.decision}
          </span>
        )}
      </div>

      {!decision ? (
        <p className="mt-3 text-sm text-muted">
          No decision yet — run{" "}
          <code className="font-mono text-ink">POST /api/ai-decision/refresh</code> (after the
          other modules have data).
        </p>
      ) : (
        <>
          <div className="mt-3 h-1.5 w-full rounded-full bg-bg">
            <div
              className="h-1.5 rounded-full bg-gold"
              style={{ width: `${Math.round(decision.confidence * 100)}%` }}
            />
          </div>
          <p className="mt-1 text-xs text-muted">
            Heuristic score strength: {Math.round(decision.confidence * 100)}% (not win probability)
          </p>
          <p className="mt-3 text-sm text-ink">{decision.rationale}</p>
          <PriceEvidence detail={decision.contributing_factors as PriceDetail} />
        </>
      )}
    </section>
  );
}


function ResearchCard({title, research}: {title: string; research: Awaited<ReturnType<typeof api.aiDecision.research>>}) {
  return <section className="rounded border border-border bg-panel p-5">
    <h2 className="font-display text-lg font-medium text-ink">{title}</h2>
    <p className="mt-1 text-xs text-muted">Versioned price-first policy evaluation against the former macro/news rules. Earlier research history remains separate.</p>
    {!research?.latest ? <p className="mt-3 text-sm text-muted">No prospective observation recorded yet.</p> : <>
      <p className="mt-3 text-sm text-ink">Candidate: {research.latest.decision} · Baseline: {research.latest.baseline_decision}</p>
      <p className="text-xs text-muted">Completed bar {research.latest.observation_date} · Coverage {Math.round(research.latest.coverage * 100)}% · Signed score {research.latest.score}</p>
      <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
        {Object.entries(research.latest.factors).map(([name, value]) => <div key={name} className="rounded border border-border p-2 text-xs">
          <div className="capitalize text-muted">{name.replace(/_/g," ")}</div>
          <div className="text-ink">{value === null ? "Unavailable" : value > 0 ? "Bullish" : value < 0 ? "Bearish" : "Neutral"}</div>
        </div>)}
      </div>
      <p className="mt-3 text-xs text-muted">Evaluated pairs: {research.evaluated} · Candidate mean: {research.candidate_mean_pct ?? "—"}% · Baseline mean: {research.baseline_mean_pct ?? "—"}%</p>
      <p className="mt-1 text-xs text-muted">{research.methodology}</p>
    </>}
  </section>;
}


function PriceEvidence({detail}:{detail:PriceDetail|null}){
 if(detail?.model_version!=="price-action-first-v1")return <p className="mt-2 text-xs text-muted">Historical or previous policy record; awaiting the price-first refresh.</p>;
 const targets=detail.liquidity?.targets??[];
 return <div className="mt-4 space-y-3 rounded border border-border p-3 text-xs">
 <p className="text-gold">Price-action-first v1 · Completed bar {detail.observation_date??"—"}</p>
 <p className="text-muted">Guard: {detail.policy?.guard?.replace(/_/g," ")??"—"} · Price coverage {detail.policy?.coverage==null?"—":Math.round(detail.policy.coverage*100)+"%"} · Macro/news direction weight: 0%</p>
 {detail.structure&&<div className="grid gap-2 sm:grid-cols-3"><div>Confirmed break<br/><span className="text-ink">{detail.structure.confirmed_at}</span></div><div>Broken level<br/><span className="text-ink">{detail.structure.broken_level}</span></div><div>Close-based invalidation<br/><span className="text-ink">{detail.structure.invalidation}</span></div></div>}
 <div>Mapped liquidity targets: {targets.length?targets.map(t=>t.level.toLocaleString()+" ("+t.distance_pct+"%)").join(" · "):"No eligible target"}</div>
 {detail.liquidity?.sweep&&<p>Latest observed sweep: {detail.liquidity.sweep.level} · {detail.liquidity.sweep.date}</p>}
 {detail.timeframes&&<p>Timeframes: {Object.entries(detail.timeframes).map(([k,v])=>k.replace(/_/g," ")+": "+(v==null?"unavailable":v>0?"bullish":v<0?"bearish":"neutral")).join(" · ")}</p>}
 {detail.intermarket?.peer&&<p>Intermarket proxy: {detail.intermarket.peer} · {detail.intermarket.divergent?"divergent":"no opposing return observed"} · {detail.intermarket.as_of}</p>}
 <p className="text-muted">Event calendar: {detail.event_risk?.state==="available"?String(detail.event_risk.count)+" recorded releases in the date window":"unavailable"}; context only, not a directional signal. Liquidity levels are price-derived estimates.</p>
 </div>
}
