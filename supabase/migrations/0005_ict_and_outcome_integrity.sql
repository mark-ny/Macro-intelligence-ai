-- Reconcile the committed schema with the ICT engine and version outcome methodology.
-- Non-destructive: existing rows remain. If natural-key duplicates exist, the
-- unique indexes fail rather than silently deleting records; reconcile them first.
begin;
alter table public.ict_signals
  add column if not exists confidence numeric,
  add column if not exists institutional_bias text,
  add column if not exists market_trend text,
  add column if not exists trend_strength numeric,
  add column if not exists premium_discount text,
  add column if not exists buy_ote_low numeric,
  add column if not exists buy_ote_high numeric,
  add column if not exists sell_ote_low numeric,
  add column if not exists sell_ote_high numeric;
create unique index if not exists ict_signals_natural_key
  on public.ict_signals(asset,timeframe,signal_type,direction,detected_at);
create table if not exists public.reinforcement_learning (
  id uuid primary key default gen_random_uuid(),
  asset text not null, timeframe text not null, prediction text not null,
  confidence numeric, trend text, trend_strength numeric,
  bos boolean, choch boolean, mss boolean,
  hh integer, hl integer, lh integer, ll integer,
  signal_type text not null, signal_direction text not null,
  price numeric not null, detected_at timestamptz not null,
  status text not null default 'PENDING', actual_direction text,
  result text, reward numeric not null default 0
);
alter table public.reinforcement_learning
  add column if not exists evaluation_version integer not null default 1,
  add column if not exists generated_at timestamptz not null default now();
-- Keep the existing natural-key contract, including on manually provisioned DBs.
create unique index if not exists reinforcement_learning_natural_key
  on public.reinforcement_learning(asset,timeframe,signal_type,signal_direction,detected_at);
alter table public.reinforcement_learning enable row level security;
revoke all on public.reinforcement_learning from anon, authenticated;
grant select, insert, update, delete on public.reinforcement_learning to service_role;
alter table public.historical_outcomes
  add column if not exists evaluation_version integer not null default 1,
  add column if not exists entry_date date,
  add column if not exists exit_date date;
create unique index if not exists historical_outcome_version_key
  on public.historical_outcomes(decision_id,evaluation_version);
create index if not exists historical_outcome_asset_version_idx
  on public.historical_outcomes(asset,evaluation_version,evaluated_at);
commit;
