from datetime import datetime,timezone
from app.services.strategy_lab_service import fill,metrics
NOW=datetime(2026,12,10,tzinfo=timezone.utc)
def position(strategy="structure_target_v1"):
    return {"status":"pending","strategy":strategy,"direction":"long","generated_at":"2026-12-01T10:00:00Z","stop":95,"target":110,"state":{}}
def bar(d,o,h,l,c):return {"datetime":d,"open":o,"high":h,"low":l,"close":c}
def test_same_candle_stop_first_and_cost():
    result=fill(position(),[bar("2026-12-02",100,112,94,105)],NOW,10000,0)
    assert result["status"]=="closed"
    assert result["state"]["reason"]=="stop_first" and result["net_pnl_usd"]<0
def test_scaled_break_even_next_bar_and_immutable_fill():
    p=position("scaled_exit_v1")
    b=bar("2026-12-02",100,107,96,104)
    result=fill(p,[b],NOW,10000,0)
    assert result["status"]=="open" and result["state"]["partial_done"]
    p.update(result)
    assert fill(p,[b],NOW,10000,0) is None
    close=fill(p,[b,bar("2026-12-03",104,106,99,102)],NOW,10000,0)
    assert close["status"]=="closed" and len(close["state"]["fills"])==2
def test_no_trades_no_fake_ratios():
    m=metrics([])
    assert m["realized_equity"]==10000 and m["trade_sharpe_unannualized"] is None and m["bootstrap"] is None
