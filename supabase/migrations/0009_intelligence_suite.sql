create table if not exists public.intraday_prices (
 asset text not null check(asset in ('XAUUSD','NQ')),
 bar_start timestamptz not null, open numeric not null, high numeric not null, low numeric not null, close numeric not null,
 primary key(asset,bar_start), check(low>0 and low<=least(open,close) and high>=greatest(open,close))
);
create table if not exists public.economic_expectations (
 id uuid primary key default gen_random_uuid(),
 event_name text not null, release_at timestamptz not null, unit text not null,
 expected numeric not null, expectation_source text not null, captured_at timestamptz not null default now(),
 actual numeric, actual_source text, actual_captured_at timestamptz,
 unique(event_name,release_at), check(captured_at<release_at),
 check((actual is null and actual_source is null and actual_captured_at is null) or
 (actual is not null and actual_source is not null and actual_captured_at>=release_at))
);
alter table public.intraday_prices enable row level security;
alter table public.economic_expectations enable row level security;
revoke all on public.intraday_prices,public.economic_expectations from public,anon,authenticated;
grant select,insert,update,delete on public.intraday_prices to service_role;
grant select,insert,update on public.economic_expectations to service_role;
