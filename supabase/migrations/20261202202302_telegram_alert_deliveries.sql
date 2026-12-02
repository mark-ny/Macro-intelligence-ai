create table if not exists public.telegram_alert_deliveries (
 alert_key text primary key check(length(alert_key) between 1 and 160),
 asset text not null check(asset in ('XAUUSD','NQ','TEST')),
 payload jsonb not null,
 status text not null check(status in ('sending','sent','failed','unknown')),
 created_at timestamptz not null default now(),
 finished_at timestamptz,
 message_id bigint,
 error_code text,
 check(status <> 'sent' or (message_id is not null and finished_at is not null))
);
create index if not exists telegram_alert_deliveries_recent on public.telegram_alert_deliveries(created_at desc);
alter table public.telegram_alert_deliveries enable row level security;
revoke all on public.telegram_alert_deliveries from public,anon,authenticated;
grant select,insert,update on public.telegram_alert_deliveries to service_role;
