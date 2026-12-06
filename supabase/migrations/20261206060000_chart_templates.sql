-- Additive only. Never store provider credentials, quotes, model data or orders here.
begin;
create table public.chart_templates (
 user_id uuid not null references auth.users(id) on delete cascade,
 slot smallint not null check(slot between 1 and 24),
 name text not null check(length(name) between 1 and 80),
 source_key text not null check(length(source_key) between 1 and 180),
 payload jsonb not null check(jsonb_typeof(payload)='object' and octet_length(payload::text)<=65536),
 updated_at timestamptz not null default now(),
 primary key(user_id,slot)
);
alter table public.chart_templates enable row level security;
revoke all on public.chart_templates from public,anon,authenticated,service_role;
grant select,insert,update,delete on public.chart_templates to authenticated;
create policy chart_template_read on public.chart_templates for select to authenticated
 using ((select auth.uid())=user_id and (select auth.jwt()->>'is_anonymous') is distinct from 'true');
create policy chart_template_create on public.chart_templates for insert to authenticated
 with check ((select auth.uid())=user_id and (select auth.jwt()->>'is_anonymous') is distinct from 'true');
create policy chart_template_update on public.chart_templates for update to authenticated
 using ((select auth.uid())=user_id and (select auth.jwt()->>'is_anonymous') is distinct from 'true')
 with check ((select auth.uid())=user_id and (select auth.jwt()->>'is_anonymous') is distinct from 'true');
create policy chart_template_delete on public.chart_templates for delete to authenticated
 using ((select auth.uid())=user_id and (select auth.jwt()->>'is_anonymous') is distinct from 'true');
commit;
