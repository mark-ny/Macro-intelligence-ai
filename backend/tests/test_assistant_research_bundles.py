from datetime import datetime,timezone,timedelta
import json,struct
import pytest
from app.services import assistant_research as research,telegram_research_state as state,telegram_chart_snapshot as chart,chat_service as chat,telegram_management_service as management

NOW=datetime(2026,12,6,10,tzinfo=timezone.utc)
def bar(minutes,close):
    return {"datetime":(NOW+timedelta(minutes=minutes)).isoformat(),"open":close,"high":close+1,"low":close-1,"close":close}

def test_complete_bars_and_conflicting_duplicates():
    a=bar(-30,100)
    assert research.completed([a,bar(-30,102),a,bar(-15,105),bar(0,108)],NOW,15)==[bar(-15,105)]
    assert research.frame_view([bar(-15*i,100+i) for i in range(1,25)],NOW,15)["state"]=="recent"

def test_alert_freshness_no_gap_no_replay():
    s=state.default();state.add_alert(s,"XAUUSD","above",105,1,NOW-timedelta(minutes=20))
    a=s["alerts"][0]
    assert state.crossing(a,[bar(-30,100),bar(-15,106)],NOW)["close"]==106
    assert state.crossing(a,[bar(-45,100),bar(-15,106)],NOW) is None
    assert state.crossing(a,[bar(-30,100),bar(0,106)],NOW) is None
    assert state.crossing({**a,"status":"triggered"},[bar(-30,100),bar(-15,106)],NOW) is None
    assert state.crossing({**a,"created":NOW.isoformat()},[bar(-30,100),bar(-15,106)],NOW) is None

def test_risk_and_management_are_hypothetical():
    assert research.risk(10000,1,100,95,2)["hypothetical_units"]==10
    for value in (float("nan"),float("inf"),-1):
        with pytest.raises(ValueError):research.risk(10000,1,100,95,value)
    assert research.management_scenario(100,95,115,105,.5)["remaining_at_target_r"]==2
    assert research.management_scenario(100,105,85,95,.5)["remaining_at_target_r"]==2
    with pytest.raises(ValueError):research.management_scenario(100,95,90,105,.5)

def test_png_dimensions_and_signature():
    image=chart.png([bar(-30,100),bar(-15,106)])
    assert image.startswith(b"\x89PNG\r\n\x1a\n")
    assert struct.unpack(">II",image[16:24])==(720,360)
    assert len(image)<1000000

def test_preferences_and_journal_limits():
    s=state.default();s["quiet"]=[22,6]
    assert state.quiet(s,NOW.replace(hour=23)) and not state.quiet(s,NOW)
    for i in range(45):state.append_journal(s,i,"note",NOW)
    assert len(s["journal"])==40
    assert not s["memory"] and not s["briefings"]

@pytest.mark.asyncio
async def test_private_tool_not_available_to_public():
    result=json.loads(await chat._tool_result("get_native_research_desk",'{"asset":"XAUUSD"}',private=False))
    assert "error" in result

@pytest.mark.asyncio
async def test_callback_wrong_destination_rejected(monkeypatch):
    monkeypatch.setattr(management,"configuration",lambda:(True,"123456:"+"a"*35,"1234"))
    result=await management.handle_command({"update_id":1,"callback_query":{"id":"abc","data":"/gold","from":{"id":1235},"message":{"chat":{"id":1235,"type":"private"}}}})
    assert result=={"ok":True}
