-- One rolling quota shared by all backend instances. No browser access.
create table if not exists public.openrouter_request_events (
  id bigint generated always as identity primary key,
  requested_at timestamptz not null default clock_timestamp()
);
alter table public.openrouter_request_events enable row level security;
revoke all on public.openrouter_request_events from public, anon, authenticated;
grant select, insert, delete on public.openrouter_request_events to service_role;
grant usage, select on sequence public.openrouter_request_events_id_seq to service_role;
create index if not exists openrouter_request_events_time_idx on public.openrouter_request_events(requested_at);
create or replace function public.reserve_openrouter_request(p_daily integer, p_minute integer)
returns boolean language plpgsql security invoker set search_path = '' as $$
declare now_at timestamptz;
begin
  perform pg_catalog.pg_advisory_xact_lock(76125501);
  now_at := pg_catalog.clock_timestamp();
  delete from public.openrouter_request_events where requested_at <= now_at - interval '24 hours';
  if (select count(*) from public.openrouter_request_events) >= greatest(0, least(50,p_daily))
     or (select count(*) from public.openrouter_request_events where requested_at > now_at - interval '1 minute') >= greatest(0,least(20,p_minute)) then
    return false;
  end if;
  insert into public.openrouter_request_events(requested_at) values (now_at);
  return true;
end $$;
revoke all on function public.reserve_openrouter_request(integer,integer) from public, anon, authenticated;
grant execute on function public.reserve_openrouter_request(integer,integer) to service_role;

create table if not exists public.macro_observations (
  series text not null, date date not null, value numeric not null,
  updated_at timestamptz not null default now(),
  primary key(series,date)
);
alter table public.macro_observations enable row level security;
revoke all on public.macro_observations from public, anon, authenticated;
grant select, insert, update on public.macro_observations to service_role;
