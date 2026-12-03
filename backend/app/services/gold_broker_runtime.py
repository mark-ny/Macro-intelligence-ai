"""Optional awake-process research loop. No webhook and no session mutation."""
import asyncio
from datetime import timedelta
from app.config import get_settings
from app.services import tickerall_service as feed,tickerall_stream as stream,gold_broker_learning as learning,gold_broker_radar as radar,gold_broker_paper as paper
from app.services.telegram_alert_service import configuration,valid_config,deliver
from app.services.signal_lifecycle_service import destination_hash
TASKS=[];RADAR={"state":"disabled","qualified":[],"candidates":[]};DIAGNOSTIC=None
def enabled():return feed.configured() and bool(learning.symbol()) and get_settings().tickerall_live_research_enabled
async def refresh_prices():
    """Bounded narrow REST catch-up when an already connected stream is fresh.
    Do not keep requesting while session is cold or quotes are absent."""
    t=feed.now();symbol=learning.symbol()
    if not paper.quote_valid(stream.snapshot()["quotes"].get(symbol),t):return
    async with feed.LOCK:
        await feed.verify_symbol(symbol)
        windows={"M15":6,"M5":3}
        if t.minute<15:windows["H1"]=24
        if t.hour%4==0 and t.minute<15:windows["H4"]=72
        for frame,hours in windows.items():
            end=feed.now()
            rows,report=await feed.request_window(symbol,frame,end-timedelta(hours=hours),end)
            await asyncio.to_thread(feed.store,symbol,frame,rows)
            if report["truncated"]:raise feed.FeedError("PartialLiveHistory")
async def notify(candidate=None,event=None):
    s=get_settings();on,token,chat=configuration()
    if not (s.tickerall_broker_alerts_enabled and on and valid_config(token,chat)):return
    fingerprint=destination_hash(token,chat)[:16];scope=feed.dataset()[:12]
    if candidate:
        if feed.now()>=feed.parse(candidate["expires_at"]):return
        key="broker-gold:v1:"+scope+":"+paper.setup_key(candidate)+":"+fingerprint
        body=(f"MT5 GOLD | EXPERIMENTAL RESEARCH\n{learning.symbol()} · {candidate['direction'].upper()} · {candidate['model']}\n"
              f"Observed bid/ask: {candidate['bid']:.3f} / {candidate['ask']:.3f}\nReference {candidate['entry']:.3f} | SL {candidate['stop']:.3f} | TP {candidate['target']:.3f}\n"
              f"Estimated net R:R {candidate['net_rr']:.2f} · quote {candidate['quote_at']}\n"
              "Unvalidated experimental setup. Not an executed order. Verify current price and risk.")
        payload={"kind":"broker_gold_research","symbol":learning.symbol(),"candidate":candidate}
    else:
        eid,kind,p=event
        if kind=="opened":return # setup message already covers the opportunity
        key="broker-paper:v1:"+scope+":"+eid+":"+fingerprint
        body=f"MT5 GOLD | PAPER LAB {kind.upper()}\n{learning.symbol()} · {p.get('reason')}\n"
        if p.get("pnl") is not None:body+=f"Simulated net P&L USD {p['pnl']:.2f}\n"
        body+="Sampled quote simulation only. No broker order or actual fill."
        payload={"kind":"broker_paper_"+kind,"symbol":learning.symbol(),"event":p}
    result,error=await deliver(key,"XAUUSD",payload,body,token,chat)
    if result not in ("sent","duplicate","previous_attempt"):raise feed.FeedError("BrokerTelegramDeliveryFailed")
async def market_loop():
    global RADAR,DIAGNOSTIC
    last_slot=None
    while True:
        try:
            now=feed.now();slot=int(now.timestamp())//900
            if slot!=last_slot:
                last_slot=slot
                await refresh_prices()
            RADAR=await asyncio.to_thread(radar.scan)
            DIAGNOSTIC=None
        except asyncio.CancelledError:raise
        except Exception as exc:
            RADAR={"state":"unavailable","qualified":[],"candidates":[]}
            DIAGNOSTIC=str(exc) if isinstance(exc,feed.FeedError) else type(exc).__name__
        await asyncio.sleep(30)
async def paper_loop():
    global DIAGNOSTIC
    while True:
        try:
            quote=stream.snapshot()["quotes"].get(learning.symbol())
            candidates=RADAR.get("qualified") or []
            candidate=radar.qualify(candidates[0],quote,feed.now()) if candidates and feed.now()<feed.parse(candidates[0]["expires_at"]) else None
            # Revalidated quotes are not permission to extend the completed
            # bar thesis beyond its original validity window.
            if candidate:
                candidate["expires_at"]=min(candidate["expires_at"],candidates[0]["expires_at"])
            event=await asyncio.to_thread(paper.tick,quote,candidate)
            if candidate:await notify(candidate=candidate)
            if event:await notify(event=event)
        except asyncio.CancelledError:raise
        except Exception as exc:DIAGNOSTIC=str(exc) if isinstance(exc,feed.FeedError) else type(exc).__name__
        await asyncio.sleep(10)
def start():
    if enabled() and not TASKS:TASKS.extend([asyncio.create_task(market_loop()),asyncio.create_task(paper_loop())])
async def stop():
    for t in TASKS:t.cancel()
    if TASKS:await asyncio.gather(*TASKS,return_exceptions=True)
    TASKS.clear()
def status():return {"enabled":enabled(),"alerts_enabled":get_settings().tickerall_broker_alerts_enabled,"diagnostic":DIAGNOSTIC,"radar":RADAR}
