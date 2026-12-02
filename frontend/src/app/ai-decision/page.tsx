import { api } from "@/lib/apiClient";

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
