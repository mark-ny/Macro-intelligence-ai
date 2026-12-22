"""One process-local, bounded tick subscription. Never persist partial bars."""
import asyncio
import json
from datetime import timedelta,datetime,timezone
from websockets.asyncio.client import connect
from app.config import get_settings
from app.services import tickerall_service as feed

from app.services import gold_tick_history as ticks
from app.services.forming_candles import FormingCandles

from app.services.sampled_ask_path import AskHistory

ASK_HISTORY = AskHistory()
QUOTES={}
FORMING=FormingCandles()
STATE={"state":"disabled","diagnostic":None}
TASK=None
WRITER=None
def ingest(frame,account_id,allowed,received):
    if not isinstance(frame,dict) or frame.get("type")!="tick" or frame.get("accountId")!=account_id or frame.get("symbol") not in allowed:return False
    try:
        t=feed.parse(frame["timestamp"]);bid=feed.finite(frame["bid"]);ask=feed.finite(frame["ask"])
        if bid<=0 or ask<bid or t>received+timedelta(seconds=5) or received-t>timedelta(minutes=2):return False
    except (KeyError,ValueError,TypeError,OverflowError,feed.FeedError):return False
    symbol=frame["symbol"];old=QUOTES.get(symbol)
    if old and t<feed.parse(old["timestamp"]):return False
    ASK_HISTORY.add(symbol,t,bid,ask)
    QUOTES[symbol]={"symbol":symbol,"timestamp":t.isoformat(),"received_at":received.isoformat(),"bid":bid,"ask":ask,"spread":ask-bid}
    FORMING.ingest(symbol,t,bid,received)
    return True

def snapshot():
    now=feed.now()
    quotes={}
    for k,v in QUOTES.items():
        age=max(0,(now-feed.parse(v["timestamp"])).total_seconds())
        quotes[k]={**v,"age_seconds":round(age,1),"fresh":age<=30 and STATE["state"]=="subscribed"}
    return {**STATE,"checked_at":now.isoformat(),"quotes":quotes,"forming":FORMING.snapshot(now) if STATE["state"]=="subscribed" else {}}

async def run():
    delay=2
    while True:
        ticks.history.reset();ASK_HISTORY.clear();QUOTES.clear();FORMING.clear();STATE.update(state="connecting",diagnostic=None)
        try:
            s=get_settings()
            info=await feed.discover();allowed=set(feed.symbols())
            if not allowed or info["missing_symbols"]:raise feed.FeedError("SymbolMappingRequired")
            async with connect("wss://api.tickerall.com/v1/stream",additional_headers={"Authorization":"Bearer "+s.tickerall_api_key},open_timeout=10,close_timeout=3,ping_interval=20,ping_timeout=15,max_size=262144,max_queue=16) as ws:
                await ws.send(json.dumps({"type":"subscribe","channels":[{"kind":"ticks","accountId":s.tickerall_account_id,"symbols":sorted(allowed)}],"correlationId":"macro-demo"}))
                accepted=False
                deadline=feed.now()+timedelta(seconds=20)
                while True:
                    raw=await asyncio.wait_for(ws.recv(),timeout=65 if accepted else max(.1,(deadline-feed.now()).total_seconds()))
                    data=json.loads(raw)
                    if not isinstance(data,dict):continue
                    if data.get("type")=="subscribed":
                        if data.get("rejected"):raise feed.FeedError("SubscriptionRejected")
                        channels=data.get("channels")
                        if not isinstance(channels,list) or not any(isinstance(c,dict) and c.get("kind")=="ticks" and c.get("accountId")==s.tickerall_account_id for c in channels):raise feed.FeedError("SubscriptionUnconfirmed")
                        accepted=True;delay=2;STATE.update(state="subscribed",diagnostic=None)
                    elif accepted:
                        received = feed.now()
                        if ingest(data, s.tickerall_account_id, allowed, received) and data["symbol"] == s.tickerall_gold_symbol.strip():
                            q = QUOTES[data["symbol"]]
                            ticks.history.add(s.tickerall_account_id, data["symbol"], feed.parse(q["timestamp"]), q["bid"], received)
        except asyncio.CancelledError:raise
        except Exception as exc:
            # Exception strings can contain headers or remote data.
            diagnostic=str(exc) if isinstance(exc,feed.FeedError) else type(exc).__name__
            STATE.update(state="reconnecting",diagnostic=diagnostic)
        # Share broker cooldown with REST collectors; clear stale quotes immediately.
        ticks.history.reset();ASK_HISTORY.clear();QUOTES.clear();FORMING.clear()
        await asyncio.sleep(feed.retry_delay(delay));delay=min(delay*2,120)

def start():
    global TASK, WRITER
    if feed.configured() and get_settings().tickerall_stream_enabled and (TASK is None or TASK.done()):
        TASK=asyncio.create_task(run())
        if WRITER is None or WRITER.done():
            WRITER = asyncio.create_task(ticks.drain())
async def stop():
    global TASK, WRITER
    if TASK:
        TASK.cancel()
        try:await TASK
        except asyncio.CancelledError:pass
        TASK=None
    if WRITER:
        WRITER.cancel()
        await asyncio.gather(WRITER, return_exceptions=True)
        WRITER = None
    await ticks.history.flush()
    ticks.history.reset();ASK_HISTORY.clear();QUOTES.clear();STATE.update(state="disabled",diagnostic=None)
