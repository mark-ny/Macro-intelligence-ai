from datetime import datetime,timezone,timedelta
from app.services.intraday_models_service import clean,complete_buckets,patterns,contiguous_tail
T=datetime(2026,1,5,tzinfo=timezone.utc)
def bars(n):
    return [{"datetime":(T+i*timedelta(minutes=15)).isoformat(),"open":100,"high":102,"low":98,"close":100} for i in range(n)]
def test_complete_aggregation_only():
    b=bars(16)
    assert len(complete_buckets(b,60))==4 and len(complete_buckets(b,240))==1
    assert len(complete_buckets(b[:15],240))==0
    assert len(complete_buckets(b[:2]+b[3:],60))==3
def test_contiguous_and_no_future():
    b=bars(30);b[-1].update(low=97,close=100)
    assert any(x["model"]=="turtle_soup" and x["side"]==1 for x in patterns(b))
    assert patterns(b[:-1])==[]
    assert len(contiguous_tail(b[:20]+b[21:]))==9
    assert len(clean(b,T+timedelta(minutes=15*29)))==29
