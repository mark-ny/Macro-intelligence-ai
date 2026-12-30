from datetime import datetime,timezone,timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from app.services import fast_scan_service as scanner
from app.services.fast_scan_service import normalize,confirmation,session_allowed,scan_slot
NOW=datetime(2026,12,2,15,47,tzinfo=timezone.utc)
def test_scanner_session_and_bucket():
    assert session_allowed("NQ",NOW)
    assert not session_allowed("NQ",NOW.replace(hour=2))
    assert scan_slot(NOW).minute==45
def test_five_minute_confirmation_requires_continuous_completed_bars():
    rows=[{"bar_start":(NOW.replace(minute=30,second=0)+timedelta(minutes=5*i)).isoformat(),"open":100,"high":101+i,"low":99,"close":100 if i<2 else 102.5} for i in range(3)]
    signal={"direction":"long","quote_at":"2026-12-02T15:30:00Z","stop":95,"targets":[{"price":120}],"entry_limit":105}
    assert confirmation(rows,signal,NOW)
    assert not confirmation(rows[1:],signal,NOW)
    assert not confirmation(rows,signal,NOW.replace(minute=44))


def test_recovery_scheduler_does_not_activate_full_refresh():
    from app import scheduler
    with patch.object(scheduler, "scheduler") as jobs:
        scheduler.start_scheduler(full_refresh=False, price_recovery=True)
        jobs.add_job.assert_called_once()
        job = jobs.add_job.call_args
        assert job.args[0] is scanner.recover_prices
        assert job.kwargs["max_instances"] == 1 and job.kwargs["coalesce"]
        trigger = job.args[1]
        for minute, expected in [(0, 12), (13, 21), (22, 36), (37, 51)]:
            assert trigger.get_next_fire_time(None, NOW.replace(minute=minute)) == NOW.replace(minute=expected)


def config():
    return SimpleNamespace(fast_scan_enabled=True, twelvedata_api_key="test", fast_scan_5m_enabled=False)


async def test_recovery_waits_for_workflow_and_respects_disabled_and_closed_sessions():
    settings = config()
    with patch.object(scanner, "get_settings", return_value=settings), patch.object(scanner, "get_supabase") as db:
        for minute in (11, 20, 35, 50):
            assert await scanner.recover_prices(NOW.replace(minute=minute)) == {}
        assert await scanner.recover_prices(NOW.replace(day=5, minute=51)) == {}  # Saturday
        settings.fast_scan_enabled = False
        assert await scanner.recover_prices(NOW.replace(minute=51)) == {}
        settings.fast_scan_enabled = True
        settings.twelvedata_api_key = ""
        assert await scanner.recover_prices(NOW.replace(minute=51)) == {}
        db.assert_not_called()


async def test_late_hourly_slot_repairs_only_missing_asset_and_obeys_atomic_budget():
    at = NOW.replace(minute=12)
    db = MagicMock()
    bars = db.table.return_value.select.return_value.eq.return_value.gte.return_value
    bars.lte.return_value.limit.return_value.execute.side_effect = [
        SimpleNamespace(data=rows) for rows in ([], [1], [], [1])
    ]
    db.rpc.return_value.execute.side_effect = [SimpleNamespace(data=True), SimpleNamespace(data=False)]
    client = MagicMock()
    response = MagicMock()
    response.json.return_value = {"values": [
        {"datetime": f"2026-12-02 {t}:00", "open": 10, "low": 9, "high": 11, "close": 10}
        for t in ("14:45", "15:00")
    ]}
    client.get = AsyncMock(return_value=response)
    with (patch.object(scanner, "get_settings", return_value=config()),
          patch.object(scanner, "get_supabase", return_value=db),
          patch.object(scanner.httpx, "AsyncClient") as http,
          patch.object(scanner, "clear_cache") as clear,
          patch.object(scanner, "refresh_alerts") as alerts,
          patch.object(scanner, "refresh_lifecycles") as lifecycle):
        http.return_value.__aenter__.return_value = client
        assert await scanner.recover_prices(at) == {"XAUUSD": "ok"}
        assert await scanner.recover_prices(at) == {"XAUUSD": "budget_exhausted_or_claimed"}
        assert db.rpc.call_args.args == ("claim_fast_scan", {
            "p_slot": "2026-12-02T15:00:00+00:00", "p_asset": "XAUUSD", "p_resolution": "15min"})
        assert bars.lte.call_args.args == ("bar_start", "2026-12-02T14:45:00+00:00")
        client.get.assert_awaited_once()
        saved, = db.table.return_value.upsert.call_args.args[0]
        assert saved["bar_start"] == "2026-12-02T14:45:00+00:00"
        db.table.return_value.update.assert_called_once_with({"status": "ok", "diagnostic": "price_only"})
        clear.assert_called_once()
        alerts.assert_not_awaited()
        lifecycle.assert_not_awaited()


async def test_delayed_workflow_can_use_recovered_bars_once_for_normal_checks():
    settings = config()
    settings.fast_scan_5m_enabled = True
    db = MagicMock()
    query = db.table.return_value.update.return_value
    query.eq.return_value = query
    query.execute.side_effect = [SimpleNamespace(data=[1]), SimpleNamespace(data=[])]
    with (patch.object(scanner, "get_settings", return_value=settings),
          patch.object(scanner, "datetime") as clock,
          patch.object(scanner.httpx, "AsyncClient"),
          patch.object(scanner, "get_supabase", return_value=db),
          patch.object(scanner, "fetch_claim", side_effect=["budget_exhausted_or_claimed", "ok", "budget_exhausted_or_claimed"]) as fetch,
          patch.object(scanner, "refresh_alerts") as alerts,
          patch.object(scanner, "refresh_lifecycles") as lifecycle):
        clock.now.return_value = NOW.replace(hour=12, minute=51)  # Gold only
        assert (await scanner.refresh())["results"] == {"XAUUSD": "recovered", "XAUUSD_5m": "ok"}
        assert (await scanner.refresh())["results"] == {"XAUUSD": "budget_exhausted_or_claimed"}
        assert [call.args[1] for call in fetch.await_args_list] == ["15min", "5min", "15min"]
        db.table.return_value.update.assert_called_with({"diagnostic": None})
        query.eq.assert_any_call("status", "ok")
        query.eq.assert_any_call("diagnostic", "price_only")
        alerts.assert_awaited_once_with(asset_filter=["XAUUSD"], require_5m=True)
        lifecycle.assert_awaited_once()
