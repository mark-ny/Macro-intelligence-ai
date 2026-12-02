from datetime import datetime,timezone,timedelta
from app.services.fast_scan_service import normalize,confirmation,session_allowed,scan_slot
NOW=datetime(2026,12,2,15,47,tzinfo=timezone.utc)
def test_scanner_session_and_bucket():
    assert session_allowed("NQ",NOW)
    assert not session_allowed("NQ",NOW.replace(hour=2))
    assert scan_slot(NOW).minute==45
def test_five_minute_confirmation_requires_continuous_completed_bars():
    rows=[{"bar_start":(NOW.replace(minute=30,second=0)+timedelta(minutes=5*i)).isoformat(),"open":100,"high":101+i,"low":99,"close":100 if i<2 else 102.5} for i in range(3)]
    signal={"direction":"long","quote_at":"2026-12-02T15:30:00Z","stop":95,"targets":[{"price":120}],"entry_limit":105}
    assert confirmation(rows,signal,NOW)
    assert not confirmation(rows[1:],signal,NOW)
    assert not confirmation(rows,signal,NOW.replace(minute=44))
