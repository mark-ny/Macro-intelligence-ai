create table if not exists public.signal_lifecycles (
 signal_key text primary key references public.telegram_alert_deliveries(alert_key),
 asset text not null check(asset in ('XAUUSD','NQ')),
 destination_hash text not null check(length(destination_hash)=64),
 status text not null check(status in ('waiting','tracking','completed','invalidated','expired','coverage_unknown')),
 state jsonb not null,
 revision integer not null default 0 check(revision>=0),
 created_at timestamptz not null default now(),
 updated_at timestamptz not null default now()
);
create index if not exists signal_lifecycles_status on public.signal_lifecycles(status,updated_at desc);
create table if not exists public.price_learning_cohorts (
 id uuid primary key default gen_random_uuid(),
 asset text not null check(asset in ('XAUUSD','NQ')),
 version text not null,
 observation_date date not null,
 frozen_at timestamptz not null,
 artifact jsonb not null,
 historical jsonb not null,
 forward jsonb,
 evaluated_at timestamptz,
 unique(asset,version,observation_date),
 check((forward is null)=(evaluated_at is null))
);
create index if not exists price_learning_cohorts_recent on public.price_learning_cohorts(asset,version,observation_date desc);
alter table public.signal_lifecycles enable row level security;
alter table public.price_learning_cohorts enable row level security;
revoke all on public.signal_lifecycles,public.price_learning_cohorts from public,anon,authenticated,service_role;
grant select,insert,update on public.signal_lifecycles,public.price_learning_cohorts to service_role;
