from datetime import datetime,timezone
from app.services.institutional_macro_service import matched_correlation,monthly_yoy,observations,relative_change
NOW=datetime(2026,12,2,tzinfo=timezone.utc)
def test_no_future_and_yoy():
    v=observations([{"date":"2025-11-01","value":100},{"date":"2026-11-01","value":104},{"date":"2026-12-03","value":999}],NOW)
    assert monthly_yoy(v)==4
    assert relative_change(v,365)==4
def test_alignment_and_constant_series():
    a={f"2026-11-{i:02}":100+i*i for i in range(1,29)}
    b={d:v*2 for d,v in a.items() if d!="2026-11-05"}
    c={d:5 for d in a}
    r=matched_correlation({"a":a,"b":b,"constant":c})
    assert r["samples"]==26 and r["matrix"][0][1]==1
    assert r["matrix"][0][2] is None
def test_no_correlation_when_insufficient():
    assert matched_correlation({"a":{"2026-01-01":1},"b":{"2026-01-01":2}})["matrix"]==[[None,None],[None,None]]
