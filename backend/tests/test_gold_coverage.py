from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import numpy as np
import pytest

from app.services import gold_alignment_research as alignment
from app.services import gold_broker_radar as radar, gold_broker_runtime as runtime
from app.services import gold_practice_diagnostics as diag, gold_practice_lane as practice
from app.services import gold_incremental_research as incremental
from app.services import tickerall_service as feed, tickerall_stream as stream
from app.services.intraday_learning_service import SHAPE
from app.services.sampled_ask_path import AskHistory

T = datetime(2026, 12, 16, 9, tzinfo=timezone.utc)
M5 = timedelta(minutes=5)
P = {"model": "ote", "side": 1, "stop": 98., "target": 110.,
     "confirmed_at": T.isoformat(), "entry": 100.}


def bar(t, close=100.):
    return {"datetime": t.isoformat(), "low": 99., "open": 100., "high": max(101., close),
            "close": close, "spread": None}


def test_waiting_stale_gap_and_breakout_are_distinct():
    bars = [bar(T + i*M5) for i in range(3)]
    check = radar.confirmation_reason
    assert check([], 1, T, T) == "awaiting_completed_m5_after_setup"
    assert check(bars[:1], 1, T+M5, T) == "insufficient_m5_bars"
    assert check(bars, 1, T+4*M5, T) == "stale_or_incomplete_m5"
    assert check([bars[0], bars[0], bars[-1]], 1, T+3*M5, T) == "missing_m5_coverage"
    assert check(bars, 1, T+3*M5, T) == "m5_breakout_unconfirmed"


def test_third_confirmation_only_in_practice_with_original_levels(monkeypatch):
    now = T + 3*M5
    bars = [bar(T - 3*M5), bar(T)]
    five = [bar(T), bar(T+M5), bar(T+2*M5, 102.)]
    quote = {"fresh": True, "timestamp": now.isoformat(), "bid": 100., "ask": 100.01}
    monkeypatch.setattr(radar, "patterns", lambda b: [P.copy()] if len(b)==1 else [])
    monkeypatch.setattr(diag.engine, "features", lambda f: (None, None, [(2,2,1,0)]*2, [0,0]))
    result, decisions = diag.explore({"M15": bars}, five, quote, now)
    assert result[0]["confirmation_bar"] == 3 and result[0]["confirmed_at"] == T.isoformat()
    assert decisions[0]["timeframe_votes"] == {"M15":1,"H1":1,"H4":0}
    assert not radar.m5_confirm(five, 1, now, now)
    assert not diag.explore({"M15": bars}, five, quote, now+M5)[0]
    five[0]["low"] = 97.
    assert diag.explore({"M15": bars}, five, quote, now)[1][0]["reason"] == "prior_stop_or_target_touch"


def test_recovered_replay_is_causal_and_does_not_claim_fills(monkeypatch):
    bars = [bar(T - i*3*M5) for i in range(24, -1, -1)]
    monkeypatch.setattr(radar, "patterns", lambda prefix: [P] if len(prefix) == 24 else [])
    five = [bar(T+i*M5, 102. if i==2 else 100.) for i in range(-2, 4)]
    assert diag.confirmation_replay(bars, five)["counts"] == {"breakout_bar_3": 1}
    del five[2]
    assert diag.confirmation_replay(bars, five)["counts"] == {"missing_m5_coverage": 1}


def test_sampled_short_path_cannot_fill_gaps_or_qualify_primary(monkeypatch):
    history = AskHistory()
    monkeypatch.setattr(stream, "ASK_HISTORY", history)
    monkeypatch.setattr(diag.engine, "symbol", lambda: "GOLD")
    p = {**P, "side": -1, "stop": 103., "target": 94.}
    bars = [bar(T)]
    for i in range(-5, 301, 5):
        history.add("GOLD", T+timedelta(seconds=i), 100., 100.1)
    assert history.sample("OTHER", T, T+M5) is None
    assert diag.path_reason(p, bars, T+M5, allow_sampled=True) is None
    assert p["path_basis"] == "sampled_native_ask"
    assert not radar.uninvalidated(p, bars, T+M5)
    assert bars[0]["spread"] is None
    history.add("GOLD", T+M5, 102.99, 103.)
    history.add("GOLD", T+M5, 100., 100.1)
    assert diag.sampled_path_reason(p, T+M5) == "prior_stop_or_target_touch"
    history.clear()
    assert diag.sampled_path_reason(p, T+M5) == "missing_historical_ask_path"
    for i in range(-5, 301, 5):
        if i not in (85,90):
            history.add("GOLD", T+timedelta(seconds=i), 100., 100.1)
    assert history.sample("GOLD", T, T+M5) is None


def test_diagnostics_distinguish_repeated_checks_and_no_setup():
    d = diag.identify(P,"m5_breakout_unconfirmed")
    row = {"historical":{"decisions":[d,d,diag.identify({},"refresh_session_unavailable")]}}
    a, b = diag.summarize([row])
    assert (a["checks"], a["distinct_setups"], b["distinct_setups"]) == (2,1,0)


@pytest.mark.parametrize("state,expected", [
    ((2,2,1,0),1), ((0,1,0,1),-1), ((2,2,0,0),0), ((1,1,1,1),0), (None,0)
])
def test_neutral_third_frame_never_overrides_opposition(state,expected):
    assert alignment.consensus(state) == expected


def test_frozen_pair_learns_independently_and_checks_integrity():
    state = (2,2,1,0)
    t = [T+3*i*M5 for i in range(10)]
    data = (np.arange(100.,110.), t, [state]*10, [0]*10)
    bars = [bar(x) for x in t]
    frozen = alignment.freeze(tuple(x[:5] for x in data), bars[:5])
    r = alignment.compare(frozen, data, bars, 5, 10)
    assert r["unanimous"]["exposed_steps"] == 0
    assert r["two_plus_neutral"]["exposed_steps"] == 4
    assert not r["automatic_promotion"] and not r["real_orders"]
    assert alignment.abstentions(data,5,10,np.zeros(SHAPE)) == {"alignment_gate_flat":3,"window_end":1}
    frozen["policies"]["unanimous"]["q"] = []
    with pytest.raises(ValueError, match="AlignmentPolicyMismatch"):
        alignment.compare(frozen, data, bars, 5, 10)


def test_legacy_forward_window_does_not_gain_retroactive_policy(monkeypatch):
    old = np.zeros(SHAPE).tolist()
    key = incremental.digest(old)
    a = {"q":old, "prior_q":old, "prior_hash":key, "weight_hash":key,
         "context":{f:[bar(T)] for f in ("M15","H1","H4")}}
    row = {"artifact":a, "frozen_at":T.isoformat()}
    future = [bar(T+3*i*M5) for i in range(1,49)]
    monkeypatch.setattr(diag.engine,"read",lambda f,*args: future if f=="M15" else [])
    result = incremental.evaluate(row)
    assert "alignment_pair" not in result
    assert result["candidate"]["decision_counts"]["missing_feature_coverage"] == 46
    future.pop()
    assert incremental.evaluate(row) is None


async def test_partial_history_retries_only_failed_frame(monkeypatch):
    monkeypatch.setattr(feed,"now",lambda:T+2*M5)
    monkeypatch.setattr(feed,"verify_symbol",AsyncMock())
    monkeypatch.setattr(runtime.learning,"symbol",lambda:"GOLD")
    monkeypatch.setattr(feed,"store",Mock())
    monkeypatch.setattr(runtime.asyncio,"sleep",AsyncMock())
    monkeypatch.setattr(feed,"retry_remaining",lambda:0)
    monkeypatch.setattr(feed,"read_retry_remaining",lambda:0)
    rows = [{"bar_start":(T+M5).isoformat()}]
    ok = {"coverage":"complete","truncated":False}
    request = AsyncMock(side_effect=[(rows,{**ok,"coverage":"partial"}),(rows,ok)])
    monkeypatch.setattr(feed,"request_window",request)
    await runtime.refresh_prices(False)
    assert request.await_count == 2
    assert request.await_args.args[2] == T-4*M5
    request.side_effect = feed.FeedError("HTTPStatus429")
    with pytest.raises(runtime.RefreshFailure,match="M5_rate_limited"):
        await runtime.refresh_prices(False)
    assert request.await_count == 3


def test_reconnect_422_reasons_are_safe_and_survive_cooldown(monkeypatch):
    def code(error, discovery=None):
        response = SimpleNamespace(status_code=422, json=lambda: {
            "error":error, "details":{"discovery":discovery}, "message":"private"})
        return feed.reconnect_error(response)
    assert code("BROKER_NOT_FOUND","failed") == "BrokerReconnectDiscoveryFailed"
    assert code("BROKER_NOT_FOUND","not-found") == "BrokerReconnectServerNotFound"
    assert code("BROKER_ACCOUNT_INVALID") == "BrokerReconnectAccountInvalid"
    monkeypatch.setattr(feed,"RECOVERY",{"last_error":code("private")})
    assert runtime.failure_code(feed.FeedError("BrokerReconnectCooldown")) == "reconnect_422_unknown"


async def test_recovery_backfills_same_instrument_and_requires_latest_bar(monkeypatch):
    monkeypatch.setattr(feed, "now", lambda: T+2*M5)
    monkeypatch.setattr(feed, "verify_symbol", AsyncMock())
    monkeypatch.setattr(runtime.learning, "symbol", lambda: "GOLD")
    fetch = AsyncMock()
    monkeypatch.setattr(runtime, "collect_frame", fetch)
    await runtime.refresh_prices(recovering=True)
    assert [call.args for call in fetch.await_args_list] == [
        ("GOLD","M5",8), ("GOLD","M15",8), ("GOLD","H1",24), ("GOLD","H4",72)]


async def test_stale_complete_response_cannot_reactivate_cached_setup(monkeypatch):
    monkeypatch.setattr(feed, "now", lambda: T+2*M5)
    monkeypatch.setattr(feed, "store", Mock())
    rows = [{"bar_start":T.isoformat()}]
    monkeypatch.setattr(feed, "request_window", AsyncMock(return_value=(
        rows, {"coverage":"complete","truncated":False})))
    with pytest.raises(runtime.RefreshFailure, match="M5_late_candle"):
        await runtime.collect_frame("GOLD","M5",3)


def test_sampled_trade_keeps_provenance_and_cannot_send_alerts(monkeypatch):
    monkeypatch.setattr(runtime.learning, "symbol", lambda: "GOLD")
    candidate = {**P, "side":-1, "stop":102., "target":94., "entry_regime":"mixed",
                 "path_basis":"sampled_native_ask","confirmation_bar":3,
                 "expires_at":(T+timedelta(seconds=10)).isoformat()}
    quote = {"timestamp":T.isoformat(), "fresh":True, "bid":100., "ask":100.01}
    state = practice.paper.initial()
    assert practice.advance(state, True, quote, candidate, T)[2] is None
    state, _, event = practice.advance(state, False, quote, candidate, T)
    assert event[2]["path_basis"] == "sampled_native_ask"
    assert event[2]["confirmation_bar"] == 3 and event[2]["execution"] == "simulation_only"
    assert event[2]["accuracy_gate"] is False and "validation" not in state
