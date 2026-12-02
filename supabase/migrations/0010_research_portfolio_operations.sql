create table if not exists public.adaptive_model_runs (
 id uuid primary key default gen_random_uuid(),
 asset text not null check(asset in ('XAUUSD','NQ')),
 model_version text not null, run_date date not null, observation_date date not null,
 created_at timestamptz not null default now(),
 training_samples integer not null check(training_samples>=0),
 validation_samples integer not null check(validation_samples>=0),
 parameters jsonb not null, metrics jsonb not null,
 forecast text not null check(forecast in ('long','short','neutral')),
 probability numeric check(probability between 0 and 1),
 unique(asset,model_version,run_date)
);
create table if not exists public.paper_positions (
 id uuid primary key default gen_random_uuid(),
 forecast_id uuid not null unique references public.research_forecasts(id),
 asset text not null check(asset in ('XAUUSD','NQ')),
 direction text not null check(direction in ('long','short')),
 generated_at timestamptz not null,
 notional_usd numeric not null default 500 check(notional_usd>0 and notional_usd<=500),
 status text not null default 'pending' check(status in ('pending','open','closed')),
 entry_date date, exit_date date, entry_price numeric, exit_price numeric,
 net_pnl_usd numeric, closed_at timestamptz,
 check(status<>'closed' or (entry_date is not null and exit_date is not null and net_pnl_usd is not null and closed_at is not null))
);
create unique index if not exists paper_one_active_per_asset on public.paper_positions(asset) where status in ('pending','open');
create table if not exists public.refresh_run_reports (
 run_id text not null, attempt integer not null check(attempt>0),
 result text not null check(result in ('success','failure','cancelled')),
 reported_at timestamptz not null default now(),
 primary key(run_id,attempt)
);
alter table public.notifications add column if not exists event_key text;
create unique index if not exists notifications_user_event_key on public.notifications(user_id,event_key);
alter table public.adaptive_model_runs enable row level security;
alter table public.paper_positions enable row level security;
alter table public.refresh_run_reports enable row level security;
revoke all on public.adaptive_model_runs,public.paper_positions,public.refresh_run_reports from public,anon,authenticated;
grant select,insert on public.adaptive_model_runs to service_role;
grant select,insert,update on public.paper_positions to service_role;
grant select,insert,update on public.refresh_run_reports to service_role;
