from datetime import datetime,timezone,timedelta
from app.services import tickerall_stream as s
def test_ticks_validate_identity_order_and_spread():
    s.QUOTES.clear()
    t=datetime(2026,1,5,tzinfo=timezone.utc)
    frame={"type":"tick","accountId":"acc_a","symbol":"GOLDm","bid":100,"ask":100.2,"timestamp":t.isoformat()}
    assert not s.ingest(frame,"acc_b",{"GOLDm"},t)
    assert not s.ingest(frame,"acc_a",{"QQQ"},t)
    assert not s.ingest({**frame,"ask":99},"acc_a",{"GOLDm"},t)
    assert s.ingest(frame,"acc_a",{"GOLDm"},t)
    assert not s.ingest({**frame,"timestamp":(t-timedelta(seconds=1)).isoformat()},"acc_a",{"GOLDm"},t)
    assert abs(s.QUOTES["GOLDm"]["spread"]-.2)<1e-8
    s.QUOTES.clear()
