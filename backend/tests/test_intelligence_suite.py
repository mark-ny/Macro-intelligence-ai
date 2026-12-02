from datetime import datetime,timezone
import pytest
from app.services.advanced_ict_service import normalize_intraday, session_windows, advanced_patterns
from app.services.macro_context_service import net_liquidity,surprise,rate_spread

def test_liquidity_units():
    assert net_liquidity(7000000,500000,100)==6400
    assert surprise(3.2,3)==0.2
    assert surprise(None,3) is None

def test_stale_spread():
    assert rate_spread({"state":"recent","value":4},{"state":"stale","value":2}) is None

def test_intraday_closed_only():
    now=datetime(2026,12,2,12,20,tzinfo=timezone.utc)
    def bar(t): return {"datetime":t,"open":1,"high":2,"low":1,"close":2}
    result=normalize_intraday([bar("2026-12-02 12:00:00"),bar("2026-12-02 12:15:00")],now)
    assert len(result)==1
    assert all(s["state"]=="incomplete" for s in session_windows(result,now))

def test_confirmed_inverse_gap():
    bars=[{"datetime":str(i),"open":o,"high":h,"low":l,"close":c} for i,(o,h,l,c) in enumerate([(1,2,1,2),(2,4,2,3),(4,5,3,4),(2,3,1,1.5)])]
    assert advanced_patterns(bars)["inverse_fvg"][0]["confirmed_at"]=="3"
