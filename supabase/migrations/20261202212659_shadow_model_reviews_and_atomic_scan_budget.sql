create table if not exists public.shadow_model_reviews (
 asset text not null check(asset in ('XAUUSD','NQ')),
 revision integer not null check(revision>0),
 operation text not null check(operation in ('select','rollback')),
 cohort_id uuid references public.price_learning_cohorts(id),
 previous_cohort_id uuid references public.price_learning_cohorts(id),
 note text not null check(length(note) between 8 and 500),
 reviewed_at timestamptz not null default now(),
 primary key(asset,revision)
);
alter table public.shadow_model_reviews enable row level security;
revoke all on public.shadow_model_reviews from public,anon,authenticated,service_role;
grant select,insert on public.shadow_model_reviews to service_role;
create or replace function public.claim_fast_scan(p_slot timestamptz,p_asset text,p_resolution text)
returns boolean
language plpgsql
security invoker
set search_path = ''
as $$
declare inserted_count integer;
begin
  if p_slot < now()-interval '20 minutes' or p_slot > now() or
     p_slot <> date_trunc('hour',p_slot)+floor(extract(minute from p_slot)/15)*interval '15 minutes'
     or p_asset not in ('XAUUSD','NQ') or p_resolution not in ('15min','5min')
  then return false; end if;
  perform pg_advisory_xact_lock(57291623);
  if (select count(*) from public.fast_scan_claims where slot>=date_trunc('day',now(),'UTC'))>=120
  then return false; end if;
  insert into public.fast_scan_claims(slot,asset,resolution)
  values(p_slot,p_asset,p_resolution) on conflict do nothing;
  get diagnostics inserted_count = row_count;
  return inserted_count=1;
end
$$;
revoke all on function public.claim_fast_scan(timestamptz,text,text) from public,anon,authenticated;
grant execute on function public.claim_fast_scan(timestamptz,text,text) to service_role;
