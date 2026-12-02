from datetime import datetime,timezone
import numpy as np
from app.services.adaptive_model_service import samples,fit,predict,features,walk_forward
from app.services.paper_portfolio_service import evaluate_position

def test_label_maturity():
    p=[100+i*.1 for i in range(250)]
    rows=samples(p)
    assert all(r[1]==r[0]+6 and r[1]<len(p) for r in rows)
    params=fit(rows)
    assert 0<=predict(params,features(p,len(p)-1))<=1

def test_walkforward_has_out_of_sample():
    p=[100+i*.03+np.sin(i/15)*3 for i in range(350)]
    r=walk_forward(p)
    assert r["evaluated"]>0 and r["cost_pct"]==0.1

def test_paper_waits_for_completed_bars_and_charges_cost():
    now=datetime(2026,1,10,tzinfo=timezone.utc)
    bars=[{"datetime":f"2026-01-{i:02d}","close":100 if i==2 else 110} for i in range(2,10)]
    pos={"generated_at":"2026-01-01T12:00:00+00:00","direction":"long","notional_usd":500,"status":"pending"}
    assert evaluate_position(pos,bars[:1],now)["status"]=="open"
    out=evaluate_position(pos,bars,now)
    assert out["exit_date"]=="2026-01-07" and out["net_pnl_usd"]==49.5
