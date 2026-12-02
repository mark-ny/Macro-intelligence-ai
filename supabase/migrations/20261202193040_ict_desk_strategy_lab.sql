create table if not exists public.ict_peer_prices (
 asset text not null check(asset in ('XAUUSD','NQ')), symbol text not null, date date not null,
 fetched_on date not null, open numeric not null check(open>0), high numeric not null, low numeric not null check(low>0), close numeric not null check(close>0),
 primary key(asset,date), check(low<=least(open,close) and high>=greatest(open,close))
);
create table if not exists public.research_desk_reports (
 asset text not null check(asset in ('XAUUSD','NQ')), observation_date date not null,
 version text not null, generated_at timestamptz not null, report jsonb not null,
 primary key(asset,observation_date,version)
);
create table if not exists public.strategy_lab_positions (
 id uuid primary key default gen_random_uuid(), strategy text not null check(strategy in ('structure_target_v1','scaled_exit_v1','displacement_v1')),
 asset text not null check(asset in ('XAUUSD','NQ')), observation_date date not null, generated_at timestamptz not null,
 direction text not null check(direction in ('long','short')), status text not null default 'pending' check(status in ('pending','open','closed','cancelled')),
 stop numeric not null check(stop>0), target numeric not null check(target>0), state jsonb not null default '{}'::jsonb, thesis jsonb not null,
 revision integer not null default 0 check(revision>=0), net_pnl_usd numeric, closed_at timestamptz,
 unique(strategy,asset,observation_date),
 check(status<>'closed' or (net_pnl_usd is not null and closed_at is not null))
);
create unique index if not exists strategy_lab_one_active on public.strategy_lab_positions(strategy,asset) where status in ('pending','open');
create index if not exists strategy_lab_history on public.strategy_lab_positions(strategy,generated_at);
alter table public.ict_peer_prices enable row level security;
alter table public.research_desk_reports enable row level security;
alter table public.strategy_lab_positions enable row level security;
revoke all on public.ict_peer_prices,public.research_desk_reports,public.strategy_lab_positions from public,anon,authenticated;
grant select,insert,update on public.ict_peer_prices to service_role;
grant select,insert on public.research_desk_reports to service_role;
grant select,insert,update on public.strategy_lab_positions to service_role;
