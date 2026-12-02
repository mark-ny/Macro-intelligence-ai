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

def test_gap_through_stop_and_scaled_full_target():
    p=position("scaled_exit_v1")
    result=fill(p,[bar("2026-12-02",100,112,96,110)],NOW,10000,0)
    assert result["status"]=="closed"
    assert [x["reason"] for x in result["state"]["fills"]]==["partial_target","target"]
    p=position();p["direction"]="short";p["stop"]=105;p["target"]=90
    result=fill(p,[bar("2026-12-02",100,104,96,99)],NOW,10000,0)
    p.update(result)
    result=fill(p,[bar("2026-12-03",108,110,107,109)],NOW,10000,0)
    assert result["status"]=="closed" and result["state"]["fills"][-1]["price"]>108

def test_capital_ignores_future_realized_pnl_and_reserves_same_day_exit():
    from app.services.strategy_lab_service import capital_before
    rows=[{"status":"closed","net_pnl_usd":500,"state":{"entry_date":"2026-12-01","last_date":"2026-12-05","notional":1000}},
          {"status":"closed","net_pnl_usd":100,"state":{"entry_date":"2026-11-01","last_date":"2026-11-05","notional":800}}]
    assert capital_before(rows,"2026-12-03")== (10100,1000)
    assert capital_before(rows,"2026-12-05")== (10100,1000)
    assert capital_before(rows,"2026-12-06")== (10600,0)
