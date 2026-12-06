\set ON_ERROR_STOP on
-- Disposable CI database only; minimal auth fixture, no production credentials.
create role anon nologin;
create role authenticated nologin;
create role service_role nologin;
create schema auth;
create table auth.users(id uuid primary key);
create function auth.uid() returns uuid language sql stable as $$ select nullif(current_setting('request.jwt.claim.sub',true),'')::uuid $$;
create function auth.jwt() returns jsonb language sql stable as $$ select coalesce(nullif(current_setting('request.jwt.claims',true),'')::jsonb,'{}'::jsonb) $$;
grant usage on schema auth to authenticated,anon;
insert into auth.users values ('11111111-1111-4111-8111-111111111111'),('22222222-2222-4222-8222-222222222222');
\ir ../migrations/20261206060000_chart_templates.sql
set role authenticated;
select set_config('request.jwt.claim.sub','11111111-1111-4111-8111-111111111111',false);
select set_config('request.jwt.claims','{"is_anonymous":false}',false);
insert into public.chart_templates(user_id,slot,name,source_key,payload) values ('11111111-1111-4111-8111-111111111111',1,'one','native:Gold:M15','{"version":1}');
do $$ begin
 if (select count(*) from public.chart_templates)<>1 then raise exception 'owner read failed'; end if;
 begin
  insert into public.chart_templates(user_id,slot,name,source_key,payload) values ('22222222-2222-4222-8222-222222222222',1,'other','native:Gold:M15','{}');
  raise exception 'cross-account insert succeeded';
 exception when insufficient_privilege then null; end;
 begin
  update public.chart_templates set user_id='22222222-2222-4222-8222-222222222222' where slot=1;
  raise exception 'owner reassignment succeeded';
 exception when insufficient_privilege then null; end;
end $$;
select set_config('request.jwt.claim.sub','22222222-2222-4222-8222-222222222222',false);
do $$ begin
 if exists(select 1 from public.chart_templates) then raise exception 'cross-account read succeeded'; end if;
 update public.chart_templates set name='bad'; if found then raise exception 'cross-account update succeeded'; end if;
 delete from public.chart_templates; if found then raise exception 'cross-account delete succeeded'; end if;
end $$;
select set_config('request.jwt.claim.sub','11111111-1111-4111-8111-111111111111',false);
select set_config('request.jwt.claims','{"is_anonymous":true}',false);
do $$ begin
 if exists(select 1 from public.chart_templates) then raise exception 'anonymous auth read succeeded'; end if;
end $$;
reset role;
do $$ begin
 if has_table_privilege('anon','public.chart_templates','SELECT') then raise exception 'anon grant'; end if;
 if has_table_privilege('service_role','public.chart_templates','SELECT') then raise exception 'unnecessary service role grant'; end if;
end $$;

\ir ../migrations/20261206064500_assistant_workspace.sql
set role authenticated;
select set_config('request.jwt.claim.sub','11111111-1111-4111-8111-111111111111',false);
select set_config('request.jwt.claims','{"is_anonymous":false}',false);
insert into public.assistant_conversations(user_id,slot,title,messages) values ('11111111-1111-4111-8111-111111111111',1,'Private research','[]');
do $$ begin
 if (select count(*) from public.assistant_conversations)<>1 then raise exception 'owner read failed'; end if;
 begin
  update public.assistant_conversations set user_id='22222222-2222-4222-8222-222222222222' where slot=1;
  raise exception 'owner reassignment succeeded';
 exception when insufficient_privilege then null; end;
end $$;
select set_config('request.jwt.claim.sub','22222222-2222-4222-8222-222222222222',false);
do $$ begin
 if exists(select 1 from public.assistant_conversations) then raise exception 'cross-account read succeeded'; end if;
 update public.assistant_conversations set title='bad'; if found then raise exception 'cross-account update succeeded'; end if;
 delete from public.assistant_conversations; if found then raise exception 'cross-account delete succeeded'; end if;
end $$;
reset role;
do $$ begin
 if has_table_privilege('authenticated','public.telegram_research_state','SELECT') or has_table_privilege('anon','public.telegram_research_state','SELECT') then raise exception 'private bot state exposed'; end if;
 if has_table_privilege('anon','public.assistant_conversations','SELECT') then raise exception 'anonymous conversation access'; end if;
end $$;
