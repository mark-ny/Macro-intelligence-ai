from datetime import datetime,timezone,timedelta
from app.services.signal_lifecycle_service import initial_state,advance
NOW=datetime(2026,12,2,15,0,tzinfo=timezone.utc)
SIGNAL={"direction":"long","entry":100,"entry_limit":101,"stop":95,"targets":[{"price":110},{"price":115}],"expires_at":"2026-12-02T15:45:00Z"}
def bar(i,o,h,l,c):
    return {"bar_start":(NOW+timedelta(minutes=15*i)).isoformat(),"open":o,"high":h,"low":l,"close":c}
def test_entry_targets_break_even_and_stop():
    st=initial_state(SIGNAL,NOW.isoformat())
    status,st=advance(st,[bar(0,102,103,100,102)],NOW+timedelta(minutes=15))
    assert status=="tracking" and st["events"][0]["code"]=="entry_zone_touched"
    status,st=advance(st,[bar(1,104,111,103,110)],NOW+timedelta(minutes=30))
    assert status=="tracking" and st["targets_hit"]==1
    assert st["events"][-1]["code"]=="break_even_review"
    status,st=advance(st,[bar(2,110,116,109,115)],NOW+timedelta(minutes=45))
    assert status=="completed" and st["targets_hit"]==2
def test_ambiguous_entry_and_gap_fail_closed():
    st=initial_state(SIGNAL,NOW.isoformat())
    status,out=advance(st,[bar(0,100,111,94,105)],NOW+timedelta(minutes=15))
    assert status=="invalidated" and not out["entry_seen"]
    assert out["events"][-1]["code"]=="entry_exit_order_unknown"
    assert advance(st,[bar(1,100,103,99,101)],NOW+timedelta(minutes=30))[0]=="coverage_unknown"
def test_only_completed_after_delivery_and_expiry():
    st=initial_state(SIGNAL,(NOW+timedelta(minutes=1)).isoformat())
    status,out=advance(st,[bar(0,100,101,99,100),bar(1,102,103,102,103),bar(2,103,104,103,104)],NOW+timedelta(minutes=45))
    assert status=="expired" and not out["entry_seen"]
def test_replay_processed_candle_does_not_duplicate():
    st=initial_state(SIGNAL,NOW.isoformat())
    b=bar(0,100,103,99,102);status,out=advance(st,[b],NOW+timedelta(minutes=15))
    assert advance(out,[b],NOW+timedelta(minutes=15))==(status,out)
