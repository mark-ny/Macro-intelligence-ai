"""Demand-aware, bounded live display sync while the existing free service is awake.

Hourly GitHub jobs remain responsible for autonomous history and training when
no browser is open. A viewer cannot multiply provider requests.
"""
import asyncio,time
from datetime import timedelta
from app.config import get_settings
from app.services import tickerall_service as gold,tickerall_stream as stream,marginpad_service as nq
from app.services.forming_candles import FormingCandles

DEMAND={"gold":{},"nasdaq":{}}
LAST={"gold":{},"nasdaq":{}}
STATUS={"gold":{"state":"idle"},"nasdaq":{"state":"idle"}}
NQ_FORMING=FormingCandles()
NQ_QUOTE={"state":"idle","price":None}
GOLD_REST={}
def rest_snapshot(symbol):
    q=GOLD_REST.get(symbol)
    if not q:return None
    if gold.now()-gold.parse(q["received_at"])>timedelta(seconds=120):return None
    return q
TASKS=[]
def touch(provider,frame):
    frames=gold.FRAMES if provider=="gold" else nq.FRAMES
    if frame in frames:DEMAND[provider][frame]=time.monotonic()
def due(provider,t):
    active=[f for f,seen in DEMAND[provider].items() if t-seen<=100]
    def interval(frame):
        seconds=gold.FRAMES[frame] if provider=="gold" else nq.FRAMES[frame]*60
        return max(60,min(900,seconds))
    return next((f for f in sorted(active,key=lambda f:LAST[provider].get(f,-1e9)) if t-LAST[provider].get(f,-1e9)>=interval(f)),None)
def snapshot(provider,frame,activate=True):
    if activate:touch(provider,frame)
    if provider=="gold":
        s=stream.snapshot()
        symbol=get_settings().tickerall_gold_symbol.strip()
        return {"quote":s["quotes"].get(symbol),"forming":s.get("forming",{}).get(symbol,{}).get(frame),"sync":STATUS[provider]}
    quote=dict(NQ_QUOTE)
    if quote.get("state")=="recent" and (nq.now()-gold.parse(quote["as_of"])).total_seconds()>30:quote["state"]="aged"
    return {"quote":quote,"forming":NQ_FORMING.snapshot(nq.now(),30).get(nq.symbol(),{}).get(frame) if quote.get("state")=="recent" else None,"sync":STATUS[provider]}
async def gold_sync(frame):
    symbol=get_settings().tickerall_gold_symbol.strip()
    if not gold.configured() or not symbol or not get_settings().tickerall_history_enabled:return {"state":"disabled"}
    if gold.LOCK.locked():return {"state":"busy"}
    h=await asyncio.to_thread(gold.history,symbol,frame)
    if not h["bars"]:return await gold.recent(symbol,frame)
    # After a sleeping backend, disconnected session, or idle browser, a
    # four-candle tail cannot bridge downtime. Re-request an overlapping
    # native recent window; scheduled repair handles older internal gaps.
    if gold.now()-gold.parse(h["bars"][-1]["datetime"])>timedelta(seconds=4*gold.FRAMES[frame]):
        return await gold.recent(symbol,frame)
    async with gold.LOCK:
        await gold.verify_symbol(symbol)
        end=gold.now()
        start=end-timedelta(seconds=max(4*gold.FRAMES[frame],120))
        bars,report=await gold.request_window(symbol,frame,start,end)
        await asyncio.to_thread(gold.store,symbol,frame,bars)
        return {"state":"updated" if report["coverage"]=="complete" and not report["truncated"] else "partial","count":len(bars)}
async def nasdaq_sync(frame):
    if not nq.enabled() or not get_settings().marginpad_history_enabled:return {"state":"disabled"}
    if nq.LOCK.locked():return {"state":"busy"}
    return await nq.collect(frame,"recent")
async def loop(provider):
    global NQ_QUOTE
    quote_at=-1e9;last_attempt=-1e9;cool_until=0.
    while True:
        try:
            t=time.monotonic()
            active=any(t-seen<=100 for seen in DEMAND[provider].values())
            if provider=="gold" and active and gold.configured() and t-quote_at>=60:
                quote_at=t
                symbol=get_settings().tickerall_gold_symbol.strip()
                observed=stream.snapshot()["quotes"].get(symbol,{})
                if observed.get("fresh"):
                    GOLD_REST.pop(symbol,None)
                elif symbol and not gold.retry_remaining() and not gold.read_retry_remaining():
                    from app.services import provider_continuity as continuity
                    try:
                        GOLD_REST[symbol]=await asyncio.wait_for(continuity.gold_rest(symbol),timeout=15)
                    except asyncio.CancelledError:raise
                    except Exception:GOLD_REST.pop(symbol,None)
            if provider=="nasdaq" and nq.enabled() and active:
                interval=120 if NQ_QUOTE.get("state") in ("market_closed","unavailable","aged") else 15
                if t-quote_at>=interval:
                    quote_at=t;NQ_QUOTE={**await nq.quote(),"checked_at":nq.now().isoformat()}
                    if NQ_QUOTE.get("state")=="recent":
                        NQ_FORMING.ingest(nq.symbol(),gold.parse(NQ_QUOTE["as_of"]),float(NQ_QUOTE["price"]),nq.now())
                    else:NQ_FORMING.clear()
            frame=due(provider,t)
            if frame and t>=cool_until and t-last_attempt>=60:
                LAST[provider][frame]=t;last_attempt=t
                result=await (gold_sync(frame) if provider=="gold" else nasdaq_sync(frame))
                STATUS[provider]={"frame":frame,"checked_at":gold.now().isoformat(),"state":result.get("state","updated"),"count":result.get("count")}
        except asyncio.CancelledError:raise
        except Exception as exc:
            reason=str(exc) if isinstance(exc,(gold.FeedError,nq.MarginError)) else type(exc).__name__
            STATUS[provider]={"state":"unavailable","diagnostic":reason,"checked_at":gold.now().isoformat()}
            cool_until=time.monotonic()+(gold.retry_delay(120) if provider=="gold" else max(120,nq.retry_remaining()))
        await asyncio.sleep(5)
def start():
    if not TASKS:TASKS.extend(asyncio.create_task(loop(p)) for p in DEMAND)
async def stop():
    for task in TASKS:task.cancel()
    if TASKS:await asyncio.gather(*TASKS,return_exceptions=True)
    TASKS.clear()
    for p in DEMAND:DEMAND[p].clear();LAST[p].clear()
    GOLD_REST.clear();NQ_FORMING.clear()
