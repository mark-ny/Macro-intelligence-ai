import type {
  AiDecision,
  BigPictureSummary,
  CalendarEvent,
  DxySnapshot,
  HistoricalOutcome,
  IctSignal,
  IntermediateSummary,
  IpdaDataRanges,
  NewsHeadline,
  OpenFloatAnalysis,
  PerformanceSummary,
  RateSnapshot,
  ShortTermSummary,
  WinRateSummary,
  YieldCurveResponse,
  YieldHistoryPoint,
} from "@/types";

const BASE_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

/**
 * Thin fetch wrapper shared by Server Components and Client Components.
 * Returns null instead of throwing on failure so pages can render a
 * friendly "backend not reachable" state.
 */
async function apiGet<T>(path: string, revalidateSeconds = 60): Promise<T | null> {
  try {
    const res = await fetch(`${BASE_URL}${path}`, {
      next: { revalidate: revalidateSeconds },
    });
    if (!res.ok) return null;
    return (await res.json()) as T;
  } catch {
    return null;
  }
}

export interface DataStatus {
  checked_at: string;
  all_recent: boolean;
  sources: { source: string; state: string; as_of: string | null; age_days: number | null; max_age_days: number }[];
}

export interface MacroIndicators {
  checked_at: string;
  methodology: string;
  indicators: { series: string; name: string; unit: string; value: number | null; change: number | null; change_from: string | null; state: string; as_of: string | null; source_url: string; yoy_pct?: number | null }[];
}

export interface ResearchForecast {
  asset: string;
  model_version: string;
  evaluated: number;
  candidate_mean_pct: number | null;
  baseline_mean_pct: number | null;
  status: string;
  methodology: string;
  latest: { observation_date: string; generated_at: string; decision: string; score: number; coverage: number; baseline_decision: string; factors: Record<string, number | null> } | null;
}

export interface IntelligenceMacro {
  fed_target_midpoint: {value:number;as_of:string}|null;
  policy: {name:string; observation:{value:number|null;as_of:string|null;state:string}|null;fed_spread_pp:number|null}[];
  liquidity: {date:string;usd_billions:number}[];
  surprises: {id:string;event_name:string;release_at:string;unit:string;expected:number;actual:number|null;surprise:number|null;expectation_source:string;actual_source:string|null}[];
  methodology:string;
}
export interface IntelligenceICT {
  asset:string; daily_as_of:string|null;intraday_as_of:string|null;
  liquidity:{side:string;level:number;date:string;distance_pct:number}[];
  daily_patterns:Record<string,Record<string,string|number>[]>;
  intraday_patterns:Record<string,Record<string,string|number>[]>;
  sessions:{date:string;name:string;state:string;coverage?:string;bars:number;expected:number;high?:number;low?:number}[];
  power_of_three:{date:string;pattern:string}[];
  methodology:string;
}
export interface AdaptiveModel {
 asset:string;model_version:string;run_date:string;observation_date:string;training_samples:number;validation_samples:number;forecast:string;probability:number;
 metrics:{evaluated:number;directional_trades:number;directional_accuracy:number|null;mean_net_return_pct:number|null;baseline_mean_net_return_pct:number|null;cost_pct:number;methodology:string};
}
export interface PaperPortfolio {
 starting_cash:number;realized_pnl:number;realized_equity:number;reserved_notional:number;closed_count:number;methodology:string;
 positions:{id:string;asset:string;direction:string;status:string;generated_at:string;entry_date:string|null;exit_date:string|null;entry_price:number|null;exit_price:number|null;net_pnl_usd:number|null}[];
}
export interface ReinforcementModel {
 asset:string;model_version:string;run_date:string;observation_date:string;training_samples:number;validation_samples:number;forecast:string;
 metrics:{evaluated:number;folds:number;turnover_units:number;mean_net_return_pct:number|null;baseline_mean_net_return_pct:number|null;additive_drawdown_pct:number|null;baseline_additive_drawdown_pct:number|null;cost_per_turnover_pct:number;status:string;methodology:string};
}
export interface ModelEvidence {
 asset:string;model_version:string;recorded:number;matured:number;non_overlapping:number;minimum_windows:number;
 candidate_mean_net_pct:number|null;baseline_mean_net_pct:number|null;mean_paired_difference_pct:number|null;descriptive_lower_bound_pct:number|null;
 status:string;automatic_promotion:boolean;cost_pct:number;methodology:string;trained_diagnostics?:ModelEvidence[];
}
export interface InstitutionalIndicator {
 code:string;name:string;unit:string;cadence:string;value:number|null;change:number|null;yoy_pct:number|null;source_url:string;state:string;as_of:string|null;
}
export interface InstitutionalMacro {
 checked_at:string;indicators:InstitutionalIndicator[];
 balance_sheets:{bank:string;value:number|null;unit:string|null;yoy_pct:number|null;state:string;as_of:string|null;source_url:string}[];
 liquidity_breadth:{expanding:number;contracting:number;flat:number;covered:number;total:number};
 financial_regime:string;inflation_regime:string;cpi_yoy:number|null;core_pce_yoy:number|null;cpi_3m_annualized_pct:number|null;recession_smoothed_pct:number|null;sahm_rule_pp:number|null;sahm_signal:boolean|null;industrial_production_yoy:number|null;m2_yoy:number|null;
 correlation:{assets:string[];matrix:(number|null)[][];samples:number;as_of:string|null;methodology:string};
 us_liquidity:{date:string;usd_billions:number}[];
 policy:{name:string;observation:{value:number|null;state:string;as_of:string|null}|null;fed_spread_pp:number|null}[];
 fed_target_midpoint:{value:number;as_of:string}|null;methodology:string;
}
export interface CompetitionReport {
 asset:string;champion:string;promotion:string;methodology:string;
 models:{model_version:string;latest:{observation_date:string;generated_at:string;decision:string;baseline_decision:string;score:number;coverage:number;factors:{price_regime:string;financial_regime:string;inflation_regime:string;input_values?:Record<string,number|null>;weights?:Record<string,number>;contributions?:Record<string,number|null>;votes?:Record<string,string|null>;guard?:string;probability_up?:number;calibration_eligible?:boolean}}|null;evidence:{recorded:number;matured:number;non_overlapping:number;minimum_windows:number;status:string;candidate_mean_net_pct:number|null;baseline_mean_net_pct:number|null};drift:{status:string;windows:number;recent_edge_pct:number|null;prior_edge_pct:number|null}}[];
 comparison:{common_windows:number;models:{model_version:string;mean_net_pct:number|null;champion_mean_net_pct:number|null;mean_edge_pct:number|null}[]};
 calibrated_model:{run_date:string;observation_date:string;probability:number;forecast:string;training_samples:number;validation_samples:number;metrics:{calibration_samples:number;test_samples:number;brier:number;raw_brier:number;base_brier:number;calibration_eligible:boolean;reliability:{low:number;high:number;count:number;mean_prediction:number;observed_frequency:number}[];methodology:string}}|null;
}
export interface IctWorkspace {
 asset:string;as_of:string|null;primary_bias:string;methodology:string;
 bars:{datetime:string;open:number;high:number;low:number;close:number}[];
 structure:{date:string;kind:string;side:number;level:number;invalidation:number;displacement:{strong:boolean;body_to_prior_range:number;body_fraction:number}|null}[];
 zones:{kind:string;date:string;side:number;low:number;high:number;mid:number;status:string;quality_score?:number}[];
 ranges:{name:string;low:number;high:number;equilibrium:number;location:string;start:string;end:string}[];
 targets:{level:number;side:string;date:string;classification:string;distance_pct:number;rank_score:number}[];
 opening:{opens:{period:string;open:number;as_of:string;return_pct:number}[];gaps:{kind:string;date:string;low:number;high:number;mid:number}[];methodology?:string};
 smt:{peer:string;state:string;as_of:string|null;events:{date:string;direction:string;breaking_instrument:string;kind:string}[];methodology?:string};
 setup:{score:number;grade:string;eligible:boolean;direction:string;checks:Record<string,boolean>;invalidation:number|null};
 sessions:{date:string;name:string;state:string;coverage?:string;bars:number;expected:number}[];power_of_three:{date:string;pattern:string}[];
}
export interface DeskReport {
 latest:{observation_date:string;generated_at:string;report:{asset:string;primary_bias:string;bias:string;setup_grade:string;setup_score:number;mode:string;
 specialists:{name:string;role:string;assessment:string;evidence:unknown}[];
 chief_strategist:{assessment:string;support:string[];conflicts:string[];targets:{level:number;distance_pct:number}[];invalidation:number|null;scenario:string;model_status:string}}}|null;
 history:{date:string;generated_at:string;bias:string;grade:string}[];
}
export interface StrategyLab {
 portfolios:{strategy:string;metrics:{starting_cash:number;realized_equity:number;closed:number;wins:number;losses:number;open:number;pending:number;cancelled:number;profit_factor:number|null;realized_drawdown_pct:number;trade_sharpe_unannualized:number|null;trade_sortino_unannualized:number|null;reserved_notional:number;loss_reasons:Record<string,number>;bootstrap:{paths:number;positions_per_path:number;p05_terminal:number;median_terminal:number;adverse_cost_terminal:number}|null};
 journal:{id:string;asset:string;direction:string;status:string;observation_date:string;generated_at:string;stop:number;target:number;net_pnl_usd:number|null;thesis:{grade:string;support:string[];conflicts:string[]};state:{entry_price?:number;entry_date?:string;risk_usd?:number;reason?:string;fills?:{date:string;price:number;quantity:number;reason:string}[]}}[]}[];
 methodology:string;
}
export interface AcademyExperimentSummary {
 closed:number;wins:number;losses:number;realized_equity:number;realized_drawdown_pct:number;profit_factor:number|null;loss_reasons:Record<string,number>;signals:number;cancelled:number;unresolved:number;net_pnl_usd:number;
}
export interface AcademyReport {
 asset:string;version:string;completed_levels:number;automatic_promotion:boolean;methodology:string;
 stages:{level:number;name:string;goal:string;status:string;criterion_met:boolean;requirement:string}[];
 snapshot:{run_date:string;observation_date:string;training_samples:number;validation_samples:number;metrics:{development:Record<string,AcademyExperimentSummary>;selected_strategy:string|null;holdout:AcademyExperimentSummary|null;train_end:string;holdout_start:string;holdout_end:string;training_bars:number;holdout_bars:number;holdout_gate:boolean;methodology:string}}|null;
 forward:{status:string;non_overlapping:number;minimum_windows:number;candidate_mean_net_pct:number|null;baseline_mean_net_pct:number|null};
 rl:{forecast:string;model_version:string;metrics:{mean_net_return_pct:number|null;baseline_mean_net_return_pct:number|null;status:string}}|null;
}
export interface ReplayRange {
 asset:string;earliest_start:string|null;latest:string|null;max_steps:number;resolution:string;observations:number;
}
export interface ReplayStep {
 state:string;index:number;earliest_start?:string;as_of?:string;version?:string;
 bars?:{datetime:string;open:number;high:number;low:number;close:number}[];
 analysis?:{bias:string;guard:string;score:number;coverage:number;structure:{side:number;broken_level:number;invalidation:number;confirmed_at:string}|null;targets:{level:number;distance_pct:number}[];timeframes?:Record<string,number|null>};
 events?:{date:string;kind:string;side:number;level:number}[];
 zones?:{date:string;kind:string;side:number;low:number;high:number;status:string}[];
 simulation?:{strategy:string;realized_equity:number;signals:number;cancelled:number;unresolved:number;journal:{direction:string;generated_at:string;entry_date:string|null;exit_date:string|null;net_pnl_usd:number;reason:string}[];active:{status:string;direction:string;generated_at:string;stop:number;target:number;entry_price:number|null;entry_date:string|null}|null};
 methodology?:string;
}
export interface LearningMetrics {
 steps:number; candidate_mean_pct?:number|null; baseline_mean_pct?:number|null; paired_difference_pct?:number|null; descriptive_lower_pct?:number|null;
 candidate_drawdown_pct?:number; baseline_drawdown_pct?:number; turnover?:number; actions?:Record<string,number>; loss_reasons?:Record<string,number>; status:string;
 training_bars?:number;validation_bars?:number;train_end?:string;validation_start?:string;validation_end?:string;start?:string;end?:string;
}
export interface LearningCohort {
 id:string;asset:string;version:string;observation_date:string;frozen_at:string;historical:LearningMetrics;forward:LearningMetrics|null;evaluated_at:string|null;
}
export interface ContinuousLearning {
 asset:string;version:string;latest:LearningCohort|null;history:LearningCohort[];forward_cohorts:number;forward_steps:number;automatic_promotion:boolean;retrain_new_bars:number;prospective_bars_required:number;methodology:string;
}
export interface TerminalSignal {
 asset:string;instrument:string;direction:string;entry:number;entry_limit:number;stop:number;targets:{price:number;rr:number}[];grade:string;score:number;quote_at:string;expires_at:string;support:string[];model_status:string;
}
export interface InstitutionalTerminal {
 asset:string;checked_at:string;series:Record<"5m"|"15m"|"1h"|"4h"|"daily"|"weekly"|"monthly",IctWorkspace["bars"]>;
 workspace:IctWorkspace;candidate:TerminalSignal|null;desk:DeskReport["latest"];
 intraday_models?:{fresh:boolean;observed_at:string|null;coverage:number;models:string[];candidates:{model:string;direction:string;entry:number;stop:number;target:number;rr:number;reason:string}[];methodology:string};
 learning:{forward_cohorts:number;forward_steps:number;latest:LearningCohort|null};data_status:DataStatus;methodology:string;
}
export interface ProxySignalEvidence {attempts:number;filled_simulations:number;target_wins:number;unknown:number;distinct_days:number;observed_target_rate:number|null;wilson_lower:number|null;known_net_sum_pct:number;reasons:Record<string,number>;state:string;minimum_attempts:number;minimum_days:number;automatic_promotion:boolean}
export interface IntradayLearning {
 asset:string;version:string;bars:number;minimum_bars:number;rules_tested:number;forward_required:number;automatic_promotion:boolean;methodology:string;
 history:{id:string;observation_date:string;frozen_at:string;historical:LearningMetrics & {signal_evidence?:ProxySignalEvidence;valid_feature_bars:number;rules_tested:number;selected_rule:{rule:Record<string,string|number>;result:RuleResult}|null;rule_holdout:RuleResult|null;development_leaders:{rule:Record<string,string|number>;result:RuleResult}[]};forward:(LearningMetrics & {signal_evidence?:ProxySignalEvidence;rule_result:RuleResult|null;exposed_steps:number})|null}[];
}
export interface RuleResult {trades:number;mean_net_pct:number|null;net_sum_pct:number;reasons:Record<string,number>}
export interface FastScanStatus {enabled:boolean;five_minute_enabled:boolean;claims_today:number;supplemental_limit:number;recent:{slot:string;asset:string;resolution:string;status:string;diagnostic:string|null}[];methodology:string}
export const api = {
 intradayLearning:(asset:string)=>apiGet<IntradayLearning>(`/api/lab/intraday-learning?asset=${asset}`,120),
 fastScanStatus:()=>apiGet<FastScanStatus>("/api/intelligence/fast-scan/status",60),

 terminal:(asset:string)=>apiGet<InstitutionalTerminal>(`/api/intelligence/terminal?asset=${asset}`,0),
 continuousLearning:(asset:string)=>apiGet<ContinuousLearning>(`/api/lab/continuous-learning?asset=${asset}`,120),

  academy:(asset:string)=>apiGet<AcademyReport>(`/api/lab/academy?asset=${encodeURIComponent(asset)}`,300),
  replayRange:(asset:string)=>apiGet<ReplayRange>(`/api/lab/replay/range?asset=${encodeURIComponent(asset)}`,300),

  ictWorkspace:(asset:string)=>apiGet<IctWorkspace>(`/api/intelligence/workspace?asset=${asset}`,120),
  researchDesk:(asset:string)=>apiGet<DeskReport>(`/api/intelligence/desk?asset=${asset}`,120),
  strategyLab:()=>apiGet<StrategyLab>("/api/lab/strategies",120),
  institutionalMacro:()=>apiGet<InstitutionalMacro>("/api/intelligence/institutional",300),
  competition:(asset:string)=>apiGet<CompetitionReport>(`/api/intelligence/competition?asset=${asset}`,180),
  reinforcementModel:(asset:string)=>apiGet<ReinforcementModel>(`/api/lab/reinforcement?asset=${asset}`,300),
  modelEvidence:(asset:string)=>apiGet<ModelEvidence>(`/api/lab/evidence?asset=${asset}`,120),
  adaptiveModel:(asset:string)=>apiGet<AdaptiveModel>(`/api/lab/models?asset=${asset}`,300),
  paperPortfolio:()=>apiGet<PaperPortfolio>("/api/lab/paper",120),
  intelligenceMacro:()=>apiGet<IntelligenceMacro>("/api/intelligence/macro",300),
  intelligenceICT:(asset:string)=>apiGet<IntelligenceICT>(`/api/intelligence/ict?asset=${asset}`,120),
  intelligenceAgents:(asset:string)=>apiGet<Record<string,unknown>>(`/api/intelligence/agents?asset=${asset}`,120),
  macroIndicators: () => apiGet<MacroIndicators>("/api/macro-indicators", 300),
  dataStatus: () => apiGet<DataStatus>("/api/data-status", 60),
  health: () => apiGet<{ status: string }>("/api/health", 0),

  treasury: {
    yieldCurve: () => apiGet<YieldCurveResponse>("/api/treasury/yield-curve"),
    history: (series: string, days = 180) =>
      apiGet<YieldHistoryPoint[]>(`/api/treasury/history?series=${series}&days=${days}`),
  },

  rates: {
    snapshot: () => apiGet<RateSnapshot>("/api/rates/snapshot"),
    history: (series: string, days = 180) =>
      apiGet<YieldHistoryPoint[]>(`/api/rates/history?series=${series}&days=${days}`),
  },

  dxy: {
    snapshot: () => apiGet<DxySnapshot>("/api/dxy/snapshot"),
    history: (days = 180) => apiGet<YieldHistoryPoint[]>(`/api/dxy/history?days=${days}`),
  },

  news: {
    headlines: (limit = 15) => apiGet<NewsHeadline[]>(`/api/news/headlines?limit=${limit}`),
    calendar: (daysAhead = 14) =>
      apiGet<CalendarEvent[]>(`/api/news/calendar?days_ahead=${daysAhead}`),
  },

  ict: {
    signals: (asset: string, limit = 20) =>
      apiGet<IctSignal[]>(`/api/ict/signals?asset=${asset}&limit=${limit}`),
  },

  aiDecision: {
    research: (asset: string) => apiGet<ResearchForecast>(`/api/ai-decision/research?asset=${asset}`),
    latest: (asset: string) => apiGet<AiDecision | null>(`/api/ai-decision/latest?asset=${asset}`),
  },

  history: {
    outcomes: (asset: string, limit = 20) =>
      apiGet<HistoricalOutcome[]>(`/api/history/outcomes?asset=${asset}&limit=${limit}`),
    winRate: (asset: string) => apiGet<WinRateSummary>(`/api/history/win-rate?asset=${asset}`),
  },

  // Notifications are intentionally absent here — the frontend reads them
  // directly from Supabase (RLS-scoped to auth.uid()). See
  // frontend/src/app/notifications/page.tsx and
  // backend/app/services/notifications_service.py for why.

  performance: {
    summary: (asset: string) =>
      apiGet<PerformanceSummary>(`/api/performance/summary?asset=${asset}`),
  },

  topDown: {
    bigPicture: (asset: string) =>
      apiGet<BigPictureSummary>(`/api/top-down/big-picture?asset=${asset}`),
    intermediate: (asset: string) =>
      apiGet<IntermediateSummary>(`/api/top-down/intermediate?asset=${asset}`),
    shortTerm: (asset: string) =>
      apiGet<ShortTermSummary>(`/api/top-down/short-term?asset=${asset}`),
  },

  macroAnalysis: {
    openFloat: (asset: string) =>
      apiGet<OpenFloatAnalysis>(`/api/macro-analysis/open-float?asset=${asset}`),
  },

  ipda: {
    dataRanges: (symbol: string) =>
      apiGet<IpdaDataRanges>(`/api/ipda/data-ranges?symbol=${symbol}`),
  },
};
