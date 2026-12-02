-- Prospective observations only. Never label revised historical data as live forecasts.
create table if not exists public.research_forecasts (
  id uuid primary key default gen_random_uuid(),
  asset text not null check(asset in ('XAUUSD','NQ')),
  model_version text not null,
  observation_date date not null,
  generated_at timestamptz not null default now(),
  decision text not null check(decision in ('long','short','neutral')),
  score numeric not null check(score between -1 and 1),
  coverage numeric not null check(coverage between 0 and 1),
  factors jsonb not null,
  baseline_decision text not null check(baseline_decision in ('long','short','neutral')),
  outcome text check(outcome in ('win','loss','neutral')),
  pnl_pct numeric,
  baseline_pnl_pct numeric,
  entry_date date,
  exit_date date,
  evaluated_at timestamptz,
  unique(asset,model_version,observation_date)
);
alter table public.research_forecasts enable row level security;
revoke all on public.research_forecasts from public, anon, authenticated;
grant select, insert, update on public.research_forecasts to service_role;
create index if not exists research_forecasts_pending_idx on public.research_forecasts(asset,generated_at) where evaluated_at is null;
