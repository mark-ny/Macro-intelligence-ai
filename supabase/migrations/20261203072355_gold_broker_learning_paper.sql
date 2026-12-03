create table if not exists public.broker_learning_cohorts (
 id uuid primary key default gen_random_uuid(), dataset text not null check(length(dataset)=64),
 symbol text not null check(length(symbol) between 1 and 80), version text not null, observation_date date not null,
 frozen_at timestamptz not null, artifact jsonb not null, historical jsonb not null, forward jsonb, evaluated_at timestamptz,
 unique(dataset,symbol,version,observation_date), check((forward is null)=(evaluated_at is null))
);
create index if not exists broker_learning_latest on public.broker_learning_cohorts(dataset,symbol,version,observation_date desc);
create table if not exists public.broker_paper_state (
 dataset text not null check(length(dataset)=64), symbol text not null, revision integer not null default 0 check(revision>=0),
 paused boolean not null default true, state jsonb not null default '{}', updated_at timestamptz not null default now(), primary key(dataset,symbol)
);
create table if not exists public.broker_paper_journal (
 dataset text not null check(length(dataset)=64), symbol text not null, event_id text not null check(length(event_id) between 1 and 96),
 event_at timestamptz not null, kind text not null check(kind in ('opened','closed','coverage_unknown')), payload jsonb not null, primary key(dataset,symbol,event_id)
);
create index if not exists broker_paper_journal_recent on public.broker_paper_journal(dataset,symbol,event_at desc);
alter table public.broker_learning_cohorts enable row level security;
alter table public.broker_paper_state enable row level security;
alter table public.broker_paper_journal enable row level security;
revoke all on public.broker_learning_cohorts,public.broker_paper_state,public.broker_paper_journal from public,anon,authenticated,service_role;
grant select,insert,update on public.broker_learning_cohorts,public.broker_paper_state to service_role;
grant select,insert on public.broker_paper_journal to service_role;
create or replace function public.commit_broker_paper(p_dataset text,p_symbol text,p_revision integer,p_state jsonb,p_paused boolean,p_event_id text,p_kind text,p_payload jsonb)
returns boolean language plpgsql security invoker set search_path='' as $$
declare changed integer;
begin
 update public.broker_paper_state set state=p_state,paused=p_paused,revision=revision+1,updated_at=now()
 where dataset=p_dataset and symbol=p_symbol and revision=p_revision;
 get diagnostics changed=row_count;
 if changed<>1 then return false; end if;
 if p_event_id is not null then
  insert into public.broker_paper_journal(dataset,symbol,event_id,event_at,kind,payload)
  values(p_dataset,p_symbol,p_event_id,now(),p_kind,p_payload);
 end if;
 return true;
end $$;
revoke all on function public.commit_broker_paper(text,text,integer,jsonb,boolean,text,text,jsonb) from public,anon,authenticated;
grant execute on function public.commit_broker_paper(text,text,integer,jsonb,boolean,text,text,jsonb) to service_role;
