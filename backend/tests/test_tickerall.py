from datetime import datetime,timezone,timedelta
import pytest
from app.services.tickerall_service import normalize,FeedError
T=datetime(2026,1,5,tzinfo=timezone.utc)
def payload():
    return {"symbol":"GOLDm","timeframe":"M15","count":2,"coverage":"complete","truncated":False,"candles":[{"timestamp":int((T+i*timedelta(minutes=15)).timestamp()),"open":100,"high":102,"low":98,"close":101} for i in range(2)]}
def test_only_completed_utc_candles():
    p=payload()
    rows=normalize(p,"GOLDm","M15",T,T+timedelta(minutes=20),T+timedelta(minutes=20))
    assert len(rows)==1 and rows[0]["bar_start"]==T.isoformat() and rows[0]["tick_volume"] is None
def test_identity_and_time_basis():
    with pytest.raises(FeedError,match="ResponseIdentityMismatch"):
        normalize(payload(),"QQQ","M15",T,T,T)
    with pytest.raises(FeedError,match="UnknownTimeBasis"):
        normalize({**payload(),"timeBasis":"broker"},"GOLDm","M15",T,T,T)
def test_bad_ohlc():
    p=payload();p["candles"][0]["high"]=99
    with pytest.raises(FeedError,match="InvalidOHLC"):
        normalize(p,"GOLDm","M15",T,T+timedelta(hours=1),T+timedelta(hours=1))
