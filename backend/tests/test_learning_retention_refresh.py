from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock
import numpy as np
import pytest
from app.services import native_retention as retention, marginpad_calibration as cal, marginpad_paper as paper, macro_indicators_service as macro
from app.services.intraday_learning_service import SHAPE

T=datetime(2026,1,1,tzinfo=timezone.utc)

def test_retention_uses_only_new_contiguous_transitions_and_preserves_weights():
    n=170
    stamps=[T+timedelta(minutes=15*i) for i in range(n)]
    bars=[{"datetime":t.isoformat(),"close":100+i*.03,"spread":None} for i,t in enumerate(stamps)]
    prices=np.array([b["close"] for b in bars])
    old=np.zeros(SHAPE);old[0,0,0,0,1,1]=.42
    prev={"id":"prior","artifact":{"q":old.tolist(),"trained_through":stamps[30].isoformat()}}
    def features(frames):return prices,stamps,[(2,2,2,0)]*n,[1]*n
    a=retention.fit({"M15":bars},features,prev)
    assert a["training"]["new_transitions"]==138
    assert a["training"]["updates"]>0 and a["training"]["unvisited_prior_cells_preserved"]==1
    assert np.asarray(a["q"])[0,0,0,0,1,1]==.42
    assert prev["artifact"]["q"]==old.tolist()
    prev["artifact"]["trained_through"]=stamps[-2].isoformat()
    assert retention.fit({"M15":bars},features,prev) is None

def test_calibration_freezes_only_prior_resolved_outcomes():
    rows=[]
    for i in range(30):
        t=T-timedelta(days=32-i)
        rows.append({"frozen_at":t.isoformat(),"evaluated_at":(t+timedelta(hours=2)).isoformat(),"forward":{"target_win":i<24}})
    future={"frozen_at":(T-timedelta(hours=1)).isoformat(),"evaluated_at":(T+timedelta(hours=1)).isoformat(),"forward":{"target_win":True}}
    a=cal.forecast(rows,T)
    assert a==cal.forecast(rows+[future],T)
    assert a["training_attempts"]==30 and a["probability"]==26/34
    assert cal.forecast(rows[:29],T) is None
    observed={"frozen_at":T.isoformat(),"evaluated_at":(T+timedelta(hours=2)).isoformat(),"artifact":{"probability_forecast":a},"forward":{"target_win":True}}
    assert cal.evaluate(rows+[observed],T)["samples"]==0
    result=cal.evaluate(rows+[observed],T+timedelta(days=1))
    assert result["samples"]==1 and result["brier"]==pytest.approx((1-a["probability"])**2)

def test_risk_reduces_never_increases_and_halts():
    s={"entry_limit":100,"stop":99,"volatility_regime":"high"}
    assert paper.risk_budget({"drawdown_pct":5},s)==paper.RISK*.25
    assert paper.risk_budget({"drawdown_pct":10},s)==0
    assert paper.risk_budget({"drawdown_pct":0},{"volatility_regime":"normal"})==paper.RISK
    assert paper.size(s,10000,paper.RISK*2) is None
    assert paper.size(s,10000,paper.RISK*.25)["planned_risk_usd"]<=12.5

@pytest.mark.asyncio
async def test_macro_single_series_isolated(monkeypatch):
    fetch=AsyncMock(return_value=[{"date":"2026-01-01","value":2.}])
    store=AsyncMock()
    monkeypatch.setattr(macro,"get_supabase",lambda:object())
    monkeypatch.setattr(macro,"_fetch_fred_series",fetch)
    monkeypatch.setattr(macro,"store_observations",store)
    monkeypatch.setattr(macro,"clear_cache",lambda:None)
    result=await macro.refresh_indicators("VIXCLS")
    assert result=={"rows_upserted":1,"series_errors":{}}
    fetch.assert_awaited_once_with("VIXCLS",days_back=800)
    assert store.await_args.args[1][0]["series"]=="VIXCLS"
    with pytest.raises(ValueError):await macro.refresh_indicators("unknown")
    fetch.side_effect=RuntimeError("provider")
    assert (await macro.refresh_indicators("VIXCLS"))["series_errors"]=={"VIXCLS":"RuntimeError"}


def test_adaptive_exits_respect_structure_and_only_use_completed_prefix():
    from app.services.native_adaptive_exits import levels
    bars=[{"datetime":(T+timedelta(minutes=15*i)).isoformat(),"high":101.,"low":99.,"close":100.} for i in range(20)]
    event={"side":1,"entry":100.,"stop":98.,"target":106.}
    plan=levels(bars,14,event)
    assert plan and plan["stop"]<=98 and plan["target"]<=106 and plan["planned_gross_r"]>=1.5
    changed=[dict(b) for b in bars];changed[15]["high"]=10000
    assert levels(changed,14,event)==plan
    assert levels(bars,14,{**event,"target":102.}) is None
    assert levels(bars,14,{**event,"stop":99.9}) is None
    assert levels(bars,14,{"side":-1,"entry":100.,"stop":102.,"target":94.})["target"]>=94
    changed[8]["datetime"]=(T+timedelta(minutes=121)).isoformat()
    assert levels(changed,14,event) is None
