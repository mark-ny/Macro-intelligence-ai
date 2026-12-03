from datetime import datetime,timezone,timedelta
from app.services.gold_broker_radar import uninvalidated,m5_confirm
T=datetime(2026,1,5,12,tzinfo=timezone.utc)
def test_post_setup_coverage_and_stop():
    p={"confirmed_at":T.isoformat(),"side":1,"stop":98,"target":105}
    b=[{"datetime":(T+i*timedelta(minutes=5)).isoformat(),"open":100,"high":101,"low":99,"close":100,"spread":.1} for i in range(2)]
    now=T+timedelta(minutes=10)
    assert uninvalidated(p,b,now)
    assert not uninvalidated(p,b[1:],now)
    b[0]["low"]=97
    assert not uninvalidated(p,b,now)
def test_no_m5_confirmation_before_setup():
    b=[{"datetime":(T+i*timedelta(minutes=5)).isoformat(),"high":101+i,"low":99,"close":100+i} for i in range(3)]
    assert not m5_confirm(b,1,T+timedelta(minutes=15),T+timedelta(minutes=15))
