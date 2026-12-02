create table if not exists public.fast_scan_claims (
 slot timestamptz not null,
 asset text not null check(asset in ('XAUUSD','NQ')),
 resolution text not null check(resolution in ('15min','5min')),
 created_at timestamptz not null default now(),
 status text not null default 'claimed' check(status in ('claimed','ok','failed')),
 diagnostic text,
 primary key(slot,asset,resolution)
);
alter table public.fast_scan_claims enable row level security;
revoke all on public.fast_scan_claims from public,anon,authenticated,service_role;
grant select,insert,update on public.fast_scan_claims to service_role;
create table if not exists public.entry_confirmation_bars (
 asset text not null check(asset in ('XAUUSD','NQ')),
 bar_start timestamptz not null,
 open numeric not null check(open>0), high numeric not null check(high>0),
 low numeric not null check(low>0), close numeric not null check(close>0),
 primary key(asset,bar_start),
 check(low<=least(open,close) and high>=greatest(open,close))
);
alter table public.entry_confirmation_bars enable row level security;
revoke all on public.entry_confirmation_bars from public,anon,authenticated,service_role;
grant select,insert,update,delete on public.entry_confirmation_bars to service_role;
