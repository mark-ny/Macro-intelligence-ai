-- Preserve existing read policies; analysis writes originate in the backend.
revoke insert,update,delete,truncate,references,trigger on public.ai_decisions,
  public.commodity_index,
  public.correlation_matrix,
  public.cot_positioning,
  public.cpi_data,
  public.dxy_data,
  public.dxy_forecasts,
  public.economic_calendar,
  public.economic_news,
  public.historical_outcomes,
  public.ict_signals,
  public.interest_rates,
  public.ipda_ranges,
  public.macro_regime,
  public.market_prices,
  public.performance_metrics,
  public.seasonality_stats,
  public.topdown_bias,
  public.treasury_yields from public,anon,authenticated;
revoke all on public.notifications from public,anon,authenticated;
grant select on public.notifications to authenticated;
grant update(read) on public.notifications to authenticated;
grant select,insert,update,delete on public.notifications to service_role;
revoke all on public.user_settings from public,anon;
revoke truncate,references,trigger on public.user_settings from authenticated;
grant select,insert,update,delete on public.user_settings to authenticated,service_role;
