from datetime import datetime,timedelta,timezone
import numpy as np
from app.services import gold_practice_recovery as recovery
from app.services import gold_broker_paper as paper,gold_practice_lane as practice
from app.services import gold_exploratory_research as explore
from app.services.intraday_learning_service import SHAPE

NOW=datetime(2026,12,17,5,0,tzinfo=timezone.utc)
GAP={"event_id":"gap:unknown","kind":"coverage_unknown","payload":{"reason":"quote_coverage_gap","closed_at":(NOW-timedelta(minutes=1)).isoformat(),"risk_usd":3.5}}

def quote(t):
    return {"timestamp":t.isoformat(),"fresh":True,"bid":100.,"ask":100.01}

def test_recovery_preserves_unresolved_outcome_and_balance():
    s=paper.initial();s.update(equity=10003.57,unknown=1,unknown_risk_reserve=3.5)
    for i in range(7):
        t=NOW+timedelta(seconds=i*10)
        s,resumed=recovery.recover(s,GAP,quote(t),t,"unknown",False)
        assert resumed==(i==6)
    assert s["unknown"]==1 and s["equity"]==10003.57
    assert s["recovered_gap_id"]==GAP["event_id"]
    assert not recovery.recover(s,GAP,quote(t),t,"unknown",False)[1]

def test_recovery_blocks_duplicate_ticks_primary_pause_and_risk():
    s=paper.initial();s["unknown_today"]=1
    s,_=recovery.recover(s,GAP,quote(NOW),NOW,"unknown",False)
    s,resumed=recovery.recover(s,GAP,quote(NOW),NOW+timedelta(seconds=10),"unknown",False)
    assert s["recovery"]["count"]==1 and not resumed
    s,resumed=recovery.recover(s,GAP,quote(NOW),NOW,"unknown",True)
    assert not resumed and s["recovery"]["count"]==0
    s.update(unknown_today=3)
    s,resumed=recovery.recover(s,GAP,quote(NOW),NOW,"unknown",False)
    assert not resumed and s["recovery"]["state"]=="risk_limit_requires_review"
    s.update(unknown_today=0,pause_reason="risk_limit_requires_review")
    assert not recovery.recover(s,GAP,quote(NOW),NOW,"unknown",False)[1]

def test_strategy_exploration_prefers_underrepresented_model():
    a={"model":"turtle_soup","side":1,"entry_regime":"mixed","net_rr":3.}
    b={**a,"model":"ote","net_rr":2.}
    learned={"buckets":{"turtle_soup|1|aligned_normal":{"n":1,"net_r":2}}}
    assert practice.select([a,b],learned)==b

def test_exploratory_reward_matches_selected_action(monkeypatch):
    monkeypatch.setattr(explore.engine,"cost",lambda b:0.05)
    prices=np.array([100.,102.,104.,106.])
    stamps=[NOW+timedelta(minutes=15*i) for i in range(4)]
    state=(2,1,0,0)
    data=(prices,stamps,[state]*4,[0]*4)
    bars=[{}]*4
    q,audit=explore.train(data,bars)
    assert audit["updates"]==108
    assert q[state+(1,2)]>q[state+(1,0)]
    assert explore.pick(q,state,0)==1
    new=explore.assess(data,bars,q,0,4)
    old=explore.assess(data,bars,np.zeros(SHAPE),0,4,True)
    assert new["exposed_steps"]==3 and new["net_sum_pct"]>0
    assert old["exposed_steps"]==0 and old["decision_counts"]["alignment_gate_flat"]==3
    assert not new["automatic_promotion"]

def test_strategy_replay_has_all_fixed_sleeves(monkeypatch):
    monkeypatch.setattr(explore,"patterns",lambda prefix:[])
    bars=[{}]*48
    data=(None,None,[(1,1,1,0)]*48,[0]*48)
    rows=explore.strategy_replay(bars,data,0,48)
    assert len(rows)==24 and all(len(r["variants"])==2 for r in rows)
    assert all(v["trades"]==0 for r in rows for v in r["variants"])
