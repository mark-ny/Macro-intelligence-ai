from datetime import datetime,timedelta,timezone
import numpy as np
from app.services import gold_practice_diagnostics as diag, gold_practice_lane as practice
from app.services import gold_paper_feedback as feedback, gold_incremental_research as incremental
from app.services import native_retention as retention
from app.services.intraday_learning_service import SHAPE
from app.services.continuous_learning_service import digest

NOW=datetime(2026,12,15,8,10,tzinfo=timezone.utc)


def test_quote_rejection_reasons():
    p={"side":1,"stop":99.,"target":103.,"entry":100.}
    assert diag.quote_reason(p,None,NOW)=="missing_or_stale_quote"
    q={"fresh":True,"timestamp":NOW.isoformat(),"bid":100.,"ask":100.01}
    assert diag.quote_reason(p,q,NOW) is None
    assert diag.quote_reason(p,{**q,"ask":100.5},NOW)=="spread_too_wide"
    assert diag.quote_reason(p,{**q,"timestamp":(NOW-timedelta(seconds=21)).isoformat()},NOW)=="quote_age_outside_20_seconds"
    assert diag.quote_reason({**p,"target":100.1},q,NOW)=="net_reward_risk_below_1_5"


def test_missing_short_ask_path_is_not_fabricated():
    p={"side":-1,"confirmed_at":(NOW-timedelta(minutes=5)).isoformat(),"stop":103.,"target":98.}
    bars=[{"datetime":p["confirmed_at"],"low":99.,"high":101.,"spread":None}]
    assert diag.path_reason(p,bars,NOW)=="missing_historical_ask_path"


def test_mixed_range_feedback_separate_from_production():
    assert practice.context_key("ote",1,"range")=="ote|1|range"
    assert practice.context_key("ote",1,"mixed")=="ote|1|mixed"
    assert feedback.context_key("ote",1,"range") is None
    assert feedback.context_key("ote",1,"mixed") is None


def test_incremental_threshold_does_not_change_primary():
    assert retention.MIN_NEW==100
    assert incremental.MIN_NEW==24
    assert incremental.FORWARD==48


def test_incremental_freeze_keeps_prior_immutable(monkeypatch):
    old=np.zeros(SHAPE).tolist()
    new=np.ones(SHAPE).tolist()
    prior={"id":"prior","artifact":{"q":old,"trained_through":"2026-12-14T12:00:00+00:00"}}
    def fit(frames,features,previous,min_new):
        assert min_new==24
        assert previous is prior
        return {"q":new,"weight_hash":digest(new),"prior_hash":digest(old),
                "trained_through":NOW.isoformat(),"training":{"new_transitions":24}}
    monkeypatch.setattr(retention,"fit",fit)
    frames={f:[{"datetime":NOW.isoformat()}] for f in ("M15","H1","H4")}
    a,h=incremental.freeze(frames,prior)
    assert h["weights_changed"] and not h["automatic_promotion"] and not h["real_orders"]
    assert a["prior_q"]==old and prior["artifact"]["q"]==old
