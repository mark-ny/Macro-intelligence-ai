from datetime import datetime,timezone
from copy import deepcopy
from app.services.telegram_alert_service import opportunity,message,valid_config
NOW=datetime(2026,12,2,16,0,tzinfo=timezone.utc)
def inputs():
    desk={"observation_date":"2026-12-01","generated_at":"2026-12-02T15:00:00Z","report":{"bias":"long","setup_grade":"A","setup_score":90,"chief_strategist":{"invalidation":95,"targets":[{"level":110},{"level":115}],"support":["structure"],"model_status":"collecting_evidence"}}}
    primary={"decision":"long","created_at":"2026-12-02T15:00:00Z","contributing_factors":{"model_version":"price-action-first-v1","observation_date":"2026-12-01"}}
    rows=[{"bar_start":"2026-12-02T15:"+m+":00Z","open":100,"high":101,"low":99,"close":100} for m in ("00","15","30","45")]
    return desk,primary,rows
def test_valid_price_signal_and_label():
    d,p,b=inputs()
    s=opportunity("NQ",d,p,"2026-12-01",b,NOW)
    assert s and s["entry"]==100 and s["stop"]==95 and s["targets"][0]["rr"]==2
    assert "not NQ futures" in message(s) and "TP1" in message(s)
def test_abstains_on_stale_conflict_invalidated_or_low_reward():
    d,p,b=inputs()
    assert opportunity("NQ",d,p,"2026-12-01",b[1:],NOW) is None
    assert opportunity("NQ",d,{**p,"decision":"short"},"2026-12-01",b,NOW) is None
    b[1]["low"]=94
    assert opportunity("NQ",d,p,"2026-12-01",b,NOW) is None
    d,p,b=inputs();d["report"]["chief_strategist"]["targets"][0]["level"]=105
    assert opportunity("NQ",d,p,"2026-12-01",b,NOW) is None
def test_config_rejects_urls():
    assert not valid_config("https://evil.invalid","@channel")
    assert valid_config("123456:"+("a"*35),"-1001234567890")
