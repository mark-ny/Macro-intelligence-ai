begin;
create table public.assistant_conversations (
 user_id uuid not null references auth.users(id) on delete cascade,
 slot smallint not null check(slot between 1 and 24),
 title text not null check(length(title) between 1 and 100),
 messages jsonb not null default '[]' check(jsonb_typeof(messages)='array' and jsonb_array_length(messages)<=40 and octet_length(messages::text)<=100000),
 updated_at timestamptz not null default now(),
 primary key(user_id,slot)
);
alter table public.assistant_conversations enable row level security;
revoke all on public.assistant_conversations from public,anon,authenticated,service_role;
grant select,insert,update,delete on public.assistant_conversations to authenticated;
create policy assistant_owner_read on public.assistant_conversations for select to authenticated using ((select auth.uid())=user_id and (select auth.jwt()->>'is_anonymous') is distinct from 'true');
create policy assistant_owner_insert on public.assistant_conversations for insert to authenticated with check ((select auth.uid())=user_id and (select auth.jwt()->>'is_anonymous') is distinct from 'true');
create policy assistant_owner_update on public.assistant_conversations for update to authenticated using ((select auth.uid())=user_id and (select auth.jwt()->>'is_anonymous') is distinct from 'true') with check ((select auth.uid())=user_id and (select auth.jwt()->>'is_anonymous') is distinct from 'true');
create policy assistant_owner_delete on public.assistant_conversations for delete to authenticated using ((select auth.uid())=user_id and (select auth.jwt()->>'is_anonymous') is distinct from 'true');
create table public.telegram_research_state (
 destination_hash text primary key check(length(destination_hash)=64),
 revision bigint not null default 0 check(revision>=0),
 state jsonb not null default '{}' check(jsonb_typeof(state)='object' and octet_length(state::text)<=100000),
 updated_at timestamptz not null default now()
);
alter table public.telegram_research_state enable row level security;
revoke all on public.telegram_research_state from public,anon,authenticated,service_role;
grant select,insert,update on public.telegram_research_state to service_role;
commit;
