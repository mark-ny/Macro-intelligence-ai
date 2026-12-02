-- Existing Supabase installations can grant direct RPC execution of this
-- internal event trigger to API roles. Keep the trigger and its owner intact.
do $$
begin
  if to_regprocedure('public.rls_auto_enable()') is not null then
    revoke execute on function public.rls_auto_enable() from public, anon, authenticated;
  end if;
end $$;
