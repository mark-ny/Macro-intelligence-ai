create table if not exists public.broker_candles (
 dataset text not null check(length(dataset)=64), symbol text not null check(length(symbol) between 1 and 80),
 timeframe text not null check(timeframe in ('M1','M5','M15','M30','H1','H4','D1','W1','MN1')),
 bar_start timestamptz not null,
 open double precision not null check(open>0 and open<'Infinity'::float8), high double precision not null check(high>0 and high<'Infinity'::float8),
 low double precision not null check(low>0 and low<'Infinity'::float8), close double precision not null check(close>0 and close<'Infinity'::float8),
 tick_volume bigint check(tick_volume>=0), spread double precision check(spread>=0 and spread<'Infinity'::float8),
 received_at timestamptz not null default now(), primary key(dataset,symbol,timeframe,bar_start),
 check(low<=least(open,close) and high>=greatest(open,close))
);
create table if not exists public.broker_history_jobs (
 dataset text not null check(length(dataset)=64), symbol text not null,
 timeframe text not null check(timeframe in ('M1','M5','M15','M30','H1','H4','D1','W1','MN1')),
 target_start timestamptz not null, cursor_at timestamptz not null, anchor_at timestamptz not null,
 status text not null check(status in ('pending','running','partial','complete','floor','failed')),
 revision integer not null default 0, lease_until timestamptz, last_result jsonb not null default '{}',
 updated_at timestamptz not null default now(), primary key(dataset,symbol,timeframe)
);
alter table public.broker_candles enable row level security;
alter table public.broker_history_jobs enable row level security;
revoke all on public.broker_candles,public.broker_history_jobs from public,anon,authenticated,service_role;
grant select,insert,update on public.broker_candles,public.broker_history_jobs to service_role;
