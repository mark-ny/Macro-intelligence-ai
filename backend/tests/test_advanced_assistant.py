from datetime import datetime,timezone,timedelta
from types import SimpleNamespace
import json
import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from app.main import app
from app import deps
from app.config import Settings
from app.services import assistant_link as link,assistant_mentor as mentor,assistant_autonomy as auto,telegram_voice as voice,chat_service as chat,gold_broker_learning as engine
NOW=datetime(2026,12,6,10,tzinfo=timezone.utc)

def test_link_challenge_single_use_and_cas(monkeypatch):
    data={"memory":False,"history":[]};revision=[0]
    def change(scope,fn):
        result=fn(data);revision[0]+=1;return result
    monkeypatch.setattr(link,"scope",lambda:"dest")
    monkeypatch.setattr(link.store,"change",change)
    monkeypatch.setattr(link.store,"load",lambda scope:(revision[0],dict(data)))
    def save(scope,rev,state):
        if rev!=revision[0]:return False
        data.update(state);revision[0]+=1;return True
    monkeypatch.setattr(link.store,"save",save)
    code=link.issue("admin")
    assert code not in str(data)
    assert not link.pair("dest","x"*32)
    assert link.pair("dest",code)
    assert not link.pair("dest",code)
    assert not link.status("other")["linked"]
    with pytest.raises(PermissionError):link.publish("other",revision[0],[])
    with pytest.raises(ValueError):link.issue("other")
    rev=link.status("admin")["revision"]
    assert link.publish("admin",rev,[{"role":"user","content":"Question"}])
    assert not link.publish("admin",rev,[])
    link.unlink("other");assert link.status("admin")["linked"]
    link.unlink("admin");assert not link.status("admin")["linked"] and data["history"]==[]

def test_private_link_routes_require_actual_role(monkeypatch):
    client=TestClient(app)
    assert client.get("/api/chat/admin/telegram-link").status_code==401
    user=SimpleNamespace(id="user-a",app_metadata={},user_metadata={"macro_admin":True})
    monkeypatch.setattr(deps,"get_supabase",lambda:SimpleNamespace(auth=SimpleNamespace(get_user=lambda _:SimpleNamespace(user=user))))
    assert client.get("/api/chat/admin/telegram-link",headers={"Authorization":"Bearer fake"}).status_code==403
    user.app_metadata={"macro_admin":True}
    monkeypatch.setattr(link,"status",lambda uid:{"linked":uid=="user-a","messages":[]})
    result=client.get("/api/chat/admin/telegram-link",headers={"Authorization":"Bearer fake"})
    assert result.status_code==200 and result.json()["linked"] and result.headers["cache-control"]=="no-store"

def test_voice_bounds_and_mentor():
    good={"duration":10,"file_size":1000,"file_id":"opaque","mime_type":"audio/ogg"}
    assert voice.valid_voice(good)
    assert not voice.valid_voice({**good,"duration":46})
    assert not voice.valid_voice({**good,"file_size":1000001})
    assert not voice.valid_voice({**good,"mime_type":"application/pdf"})
    s={}
    mentor.quiz(s,"A");assert mentor.progress(s)["completed"]==0
    mentor.quiz(s,"B");assert mentor.progress(s)["completed"]==1
    mentor.mistake(s,"early_entry note",3);mentor.mistake(s,"early_entry note",3)
    assert mentor.progress(s)["mistakes"]=={"early_entry":1}

def test_change_notification_never_confuses_policy_or_shrinking_sample():
    a={"policy":"a","outcomes":100,"gate":True,"lower":.82}
    assert auto.change_kind(a,{**a,"outcomes":101,"gate":False})=="validation_gate_lost"
    assert auto.change_kind(a,{**a,"policy":"b","gate":False})=="policy_changed"
    assert auto.change_kind(a,{**a,"outcomes":99,"gate":False}) is None

def test_trailing_next_bar_only():
    bars=[]
    for i in range(20):
        bars.append({"datetime":(NOW+timedelta(minutes=15*i)).isoformat(),"open":100.,"high":100.4,"low":99.8,"close":100.,"spread":None})
    bars[1].update(open=100.,high=101.2,low=99.8,close=101.1)
    bars[2].update(open=101.1,high=101.3,low=100.5,close=101.)
    bars[3].update(open=101.,high=101.2,low=100.4,close=101.)
    bars[4].update(open=101.,high=101.1,low=99.5,close=100.)
    rule={"model":"test","stop_factor":1.,"target_r":2.}
    events={0:[{"model":"test","side":1,"entry":100.,"stop":99.,"target":103.}]}
    base=engine.simulate(bars,events,rule,0,len(bars))
    trail=engine.simulate(bars,events,{**rule,"trailing_research":True},0,len(bars))
    assert base["trades"]==trail["trades"]==1
    assert trail["net_sum_pct"]<base["net_sum_pct"] or trail["loss_and_exit_reasons"].get("stop")==1

@pytest.mark.asyncio
@respx.mock
async def test_native_streaming_deltas(monkeypatch):
    settings=Settings(openrouter_api_key="fixture",openrouter_model="nvidia/nemotron-3.5-super-vl:free")
    monkeypatch.setattr(chat,"get_settings",lambda:settings)
    reservations=[]
    monkeypatch.setattr(chat,"_reserve_request",lambda s:reservations.append(1))
    body="data: "+json.dumps({"choices":[{"delta":{"content":"First "},"finish_reason":None}]})+"\n\n"+"data: "+json.dumps({"choices":[{"delta":{"content":"second"},"finish_reason":"stop"}]})+"\n\ndata: [DONE]\n\n"
    respx.post(chat.OPENROUTER_URL).mock(return_value=httpx.Response(200,text=body))
    events=[x async for x in chat.stream_chat([{"role":"user","content":"Hello"}])]
    assert events==[{"type":"delta","text":"First "},{"type":"delta","text":"second"},{"type":"done","truncated":False}]
    assert reservations==[1]


def test_pre_pairing_reply_cannot_overwrite_shared_history(monkeypatch):
    from app.services import telegram_research_state as store
    state={"memory":True,"linked_user":"admin","history":[{"role":"user","content":"new shared thread"}]}
    monkeypatch.setattr(store,"change",lambda scope,fn:fn(state))
    store.persist_history("scope",[{"role":"user","content":"old private context"}])
    assert state["history"]==[{"role":"user","content":"new shared thread"}]
