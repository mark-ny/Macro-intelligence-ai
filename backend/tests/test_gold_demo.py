"""Every broker response in this suite is mocked. Never send a test trade."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock

import httpx
import pytest

from app.services import gold_demo as demo

NOW=datetime(2026,12,23,11,0,tzinfo=timezone.utc)


@pytest.fixture
def setup(monkeypatch):
    config=SimpleNamespace(tickerall_demo_dataset="b"*64,tickerall_account_id="demo",tickerall_api_key="fixture")
    monkeypatch.setattr(demo.feed,"get_settings",lambda:config)
    monkeypatch.setattr(demo.feed,"configured",lambda:True)
    monkeypatch.setattr(demo.feed,"dataset",lambda:"b"*64)
    monkeypatch.setattr(demo.paper.learning,"symbol",lambda:"XAUUSD")
    monkeypatch.setattr(demo.calendar,"status",lambda *_:{"state":"reviewed_open"})
    monkeypatch.setattr(demo.feed,"now",lambda:NOW)
    quote={"bid":3000.,"ask":3000.1,"timestamp":NOW.isoformat(),"fresh":True}
    monkeypatch.setattr(demo,"live_quote",lambda:quote)
    c={"model":"turtle_soup","side":1,"entry":3000.1,"stop":2995.,"target":3015.,
       "entry_regime":"aligned_normal","net_rr":2,"confirmed_at":(NOW-timedelta(minutes=5)).isoformat(),
       "expires_at":(NOW+timedelta(seconds=18)).isoformat()}
    roster={"server":"FBS-Demo","broker":"mt5","id":"demo","isDemo":True,"hot":True,"readOnly":False}
    raw={**roster,"status":"online","positions":[],"orders":[],"ordersCount":0,"ordersTruncated":False,
         "account":{"equity":10000,"balance":10000,"freeMargin":10000,"accountType":"demo",
                    "currency":"USD","isCent":False}}
    spec={"name":"XAUUSD","specSource":"broker","profitCurrency":"USD","tickValueCurrency":{"code":"USD"},
          "tickValueAccount":1,"point":.01,"tickSize":.01,"volumeMin":.01,"volumeMax":20,
          "volumeStep":.01,"contractSize":100,"stopLevel":5}
    row={"revision":1,"paused":False,"state":{}}
    monkeypatch.setattr(demo.feed,"roster_account",AsyncMock(return_value=roster))
    async def get(path,params=None):
        return {"spec":spec} if path.endswith("/spec") else raw
    monkeypatch.setattr(demo.feed,"get",get)
    events=[]
    def save(record,state,event=None,paused=None):
        if record["revision"]!=row["revision"]:
            raise demo.Blocked("state_changed")
        row["revision"]+=1
        row["state"]=deepcopy(state)
        if paused is not None:row["paused"]=paused
        if event:events.append(event)
    monkeypatch.setattr(demo,"save",save)
    monkeypatch.setattr(demo,"load",lambda:deepcopy(row))
    client=MagicMock()
    async def accept(url,headers,json):
        assert row["state"]["active"]["status"]=="confirmation_required"
        return httpx.Response(201,json={**json,"ticket":21,"status":"open"})
    post=AsyncMock(side_effect=accept)
    client.return_value.__aenter__.return_value.post=post
    monkeypatch.setattr(demo.httpx,"AsyncClient",client)
    monkeypatch.setattr(demo,"STATUS",{})
    return SimpleNamespace(**locals())


@pytest.mark.parametrize("key,value", [("isDemo",False),("isDemo",1),("broker","mt4"),("server","other"),
                                       ("id","different"),("status","offline"),("ordersCount",1),
                                       ("positions",[{}]),("ordersTruncated",True)])
async def test_other_account_or_exposure_never_trades(setup,key,value):
    setup.raw[key]=value
    await demo.tick([setup.c])
    setup.post.assert_not_awaited()


@pytest.mark.parametrize("case",["read_only","unknown","pin","symbol","risk","volume","stale","session","daily","pause","spec","expired","wrong_type"])
async def test_fail_closed(setup,monkeypatch,case):
    x=setup
    if case=="read_only":x.roster["readOnly"]=True
    if case=="unknown":x.roster.pop("readOnly")
    if case=="pin":x.config.tickerall_demo_dataset="a"*64
    if case=="symbol":monkeypatch.setattr(demo.paper.learning,"symbol",lambda:"XAUUSDm")
    if case=="risk":x.raw["account"]["equity"]=100
    if case=="volume":x.spec["volumeMin"]=.11
    if case=="stale":x.quote["fresh"]=False
    if case=="session":monkeypatch.setattr(demo.calendar,"status",lambda *_:{"state":"reviewed_closed"})
    if case=="daily":x.row["state"].update(day=NOW.date().isoformat(),start=11000,attempts=1)
    if case=="pause":x.row["paused"]=True
    if case=="spec":x.spec["specSource"]="estimate"
    if case=="expired":x.c["expires_at"]=NOW.isoformat()
    if case=="wrong_type":x.raw["account"]["accountType"]="real"
    assert await demo.tick([x.c]) not in ("accepted","demo_check_failed")
    x.post.assert_not_awaited()


def test_lot_precision_and_increment_are_checked_separately(setup):
    spec=setup.spec
    spec["volumeMin"]=0.010000000000000002
    assert float(demo.contract(spec)[0])==0.01
    spec["volumeStep"]=0.03
    with pytest.raises(demo.Blocked,match="volume_step_mismatch"):
        demo.contract(spec)
    spec.update(volumeMin=0.10000000000000002,volumeStep=0.1)
    assert float(demo.contract(spec)[0])==0.10
    spec.update(volumeMin=0.10000001,volumeStep=0.00000001)
    with pytest.raises(demo.Blocked,match="minimum_lot_above_limit"):
        demo.contract(spec)


async def test_fbs_minimum_at_cap_uses_existing_risk_checks(setup):
    x=setup
    x.spec.update(volumeMin=0.10,volumeStep=0.10,volumeMax=100)
    assert demo.report()["max_lots"]==0.10
    assert await demo.tick([])=="waiting_for_signal"
    # Risk including costs is about $66 against a $50 per-entry budget.
    assert await demo.tick([x.c])=="minimum_lot_exceeds_risk"
    x.post.assert_not_awaited()
    x.raw["account"].update(equity=20000,balance=20000,freeMargin=20000)
    assert await demo.tick([x.c])=="accepted"
    x.post.assert_awaited_once()
    assert x.post.await_args.kwargs["json"]["volume"]==0.10
    assert 50 < x.row["state"]["active"]["risk_usd"] < 100


@pytest.mark.parametrize("case,reason",[
    ("over_cap","minimum_lot_above_limit"),
    ("daily_budget","minimum_lot_exceeds_risk"),
    ("attempts","daily_attempt_limit"),
    ("real","verified_fbs_demo_required"),
    ("other_broker","verified_fbs_demo_required"),
])
async def test_demo_cap_does_not_override_guards(setup,case,reason):
    x=setup
    x.raw["account"].update(equity=20000,balance=20000,freeMargin=20000)
    x.spec.update(volumeMin=0.10,volumeStep=0.10)
    if case=="over_cap":x.spec.update(volumeMin=0.11,volumeStep=0.01)
    if case=="daily_budget":x.row["state"].update(day=NOW.date().isoformat(),start=20400,attempts=1)
    if case=="attempts":x.row["state"].update(day=NOW.date().isoformat(),start=20000,attempts=3)
    if case=="real":x.raw["isDemo"]=False
    if case=="other_broker":x.roster["server"]="Other-Demo"
    assert await demo.tick([x.c])==reason
    x.post.assert_not_awaited()


async def test_one_demo_ticket_and_confirmed_outcome_only(setup,monkeypatch):
    x=setup
    assert await demo.tick([])=="waiting_for_signal"
    x.post.assert_not_awaited()
    assert await demo.tick([x.c])=="accepted"
    args=x.post.await_args
    assert args.args[0]=="https://api.tickerall.com/v1/accounts/demo/orders"
    assert args.kwargs["headers"]["Idempotency-Key"]
    assert args.kwargs["json"]=={"symbol":"XAUUSD","side":"BUY","type":"market","volume":.01,
                                 "stopLoss":2995,"takeProfit":3015}
    x.raw["positions"]=[{**args.kwargs["json"],"ticket":21,"entryPrice":3000.2,"openTime":NOW.isoformat()}]
    assert await demo.tick([x.c])=="open"
    assert await demo.tick([x.c])=="open"
    x.raw["positions"]=[]
    trade={"ticket":"21","complete":False,"side":"BUY","volume":.01,"openPrice":3000.2,
           "symbol":"XAUUSD","closePrice":3015.1,"profit":14.9,"swap":-.2,"commission":-.1,
           "openTime":NOW.isoformat(),"closeTime":(NOW+timedelta(minutes=10)).isoformat()}
    monkeypatch.setattr(demo.feed,"now",lambda:NOW+timedelta(minutes=12))
    async def get(path,params=None):
        return {"trades":[trade]} if path.endswith("/history") else x.raw
    monkeypatch.setattr(demo.feed,"get",get)
    monkeypatch.setattr(demo,"get_supabase",Mock())
    monkeypatch.setattr(demo.practice,"outcome_rows",lambda *_:[])
    assert await demo.tick([x.c])=="awaiting_broker_close"
    trade["complete"]=True
    trade["ticket"]="22"
    assert await demo.tick([x.c])=="awaiting_broker_close"
    trade["ticket"]="21"
    assert await demo.tick([])=="closed"
    assert x.row["state"]["feedback"]["examples"]==1
    assert x.row["state"]["last_close"]["pnl"]==14.6
    assert [e[1] for e in x.events]==["opened","closed"]
    x.post.assert_awaited_once()


@pytest.mark.parametrize("response",[httpx.ReadTimeout("private"),httpx.Response(409,json={"outcome":"unknown"}),
                                     httpx.Response(201,json={"ticket":7,"status":"open"})])
async def test_unknown_never_retries_or_invents_fill(setup,response):
    setup.post.side_effect=[response]
    for _ in range(3):
        assert await demo.tick([setup.c])=="confirmation_required"
    assert not setup.events
    setup.post.assert_awaited_once()


async def test_read_only_key_pauses_and_claim_race_stops_order(setup,monkeypatch):
    setup.post.side_effect=[httpx.Response(403,json={"error":"READ_ONLY"})]
    assert await demo.tick([setup.c])=="permission_denied"
    assert setup.row["paused"] and not setup.events
    assert await demo.tick([setup.c])=="paused"
    setup.row.update(paused=False,state={})
    monkeypatch.setattr(demo,"save",Mock(side_effect=demo.Blocked("state_changed")))
    assert await demo.tick([setup.c])=="state_changed"
    setup.post.assert_awaited_once()
