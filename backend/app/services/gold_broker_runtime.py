"""Optional awake-process research loop. No webhook and no session mutation."""
import asyncio
from datetime import timedelta
from app.config import get_settings
from app.services import tickerall_service as feed,tickerall_stream as stream,gold_broker_learning as learning,gold_broker_radar as radar,gold_broker_paper as paper
from app.services.telegram_alert_service import configuration,valid_config,deliver
from app.services.signal_lifecycle_service import destination_hash
TASKS=[];RADAR={"state":"disabled","qualified":[],"candidates":[]};DIAGNOSTIC=None
def enabled():return feed.configured() and bool(learning.symbol()) and get_settings().tickerall_live_research_enabled
async def refresh_prices(full=True):
    """Bounded REST collection, independent of optional WebSocket.
    Account verification prevents candle requests on cold sessions."""
    t=feed.now();symbol=learning.symbol()
    async with feed.LOCK:
        await feed.verify_symbol(symbol)
        windows={"M5":3}
        if full:
            windows["M15"]=6
            if t.minute<15:windows["H1"]=24
            if t.hour%4==0 and t.minute<15:windows["H4"]=72
        for frame,hours in windows.items():
            end=feed.now()
            rows,report=await feed.request_window(symbol,frame,end-timedelta(hours=hours),end)
            await asyncio.to_thread(feed.store,symbol,frame,rows)
            if report["truncated"] or report["coverage"]!="complete":raise feed.FeedError("PartialLiveHistory")
async def notify(candidate=None,event=None):
    s=get_settings();on,token,chat=configuration()
    if not (s.tickerall_broker_alerts_enabled and on and valid_config(token,chat)):return
    fingerprint=destination_hash(token,chat)[:16];scope=feed.dataset()[:12]
    if candidate:
        if feed.now()>=feed.parse(candidate["expires_at"]) or not candidate.get("accuracy_gate"):return
        from app.services import broker_session_calendar as calendar
        if calendar.status(learning.symbol(),feed.now())["state"] in ("reviewed_closed","review_required"):return
        from app.services.research_news_guard import check
        if not (await check(feed.now()))["allowed"]:return
        if feed.now()>=feed.parse(candidate["expires_at"]):return
        # Recheck durable policy evidence after the asynchronous news guard.
        from app.services import gold_signal_validation as validation
        row=await asyncio.to_thread(paper.load_state,False)
        stats=(row or {}).get("state",{}).get("validation")
        if not row or row["paused"] or not stats or stats["policy_id"]!=candidate.get("policy_id"):return
        evidence=validation.evidence(stats,feed.now())
        if not evidence["alert_eligible"] or not evidence["regimes"].get(candidate.get("entry_regime"),{}).get("eligible"):return
        if feed.now()>=feed.parse(candidate["expires_at"]):return
        key="broker-gold:v1:"+scope+":"+paper.setup_key(candidate)+":"+fingerprint
        body=(f"MACRO INTELLIGENCE AI\nGold · MT5 research alert\n────────────────────\n\n{learning.symbol()} · {candidate['direction'].upper()} · {candidate['model']}\n"
              f"\nKEY LEVELS\n• Observed bid/ask: {candidate['bid']:.3f} / {candidate['ask']:.3f}\n• Reference {candidate['entry']:.3f}\n• SL {candidate['stop']:.3f}\n• TP {candidate['target']:.3f}\n\nEVIDENCE & RISK\n"
              f"Estimated net R:R {candidate['net_rr']:.2f} · quote {candidate['quote_at']}\n"
              "Model-specific paper evidence passed the research gate; no guaranteed accuracy or actual fill. Verify current price and risk.")
        payload={"kind":"broker_gold_research","symbol":learning.symbol(),"candidate":candidate}
    else:
        eid,kind,p=event
        if kind=="opened" or not p.get("accuracy_gate"):return # only report lifecycle of evidence-gated entries
        key="broker-paper:v1:"+scope+":"+eid+":"+fingerprint
        body=f"MACRO INTELLIGENCE AI\nGold paper laboratory\n────────────────────\n\n{kind.upper()}\n{learning.symbol()} · {p.get('reason')}\n"
        if p.get("pnl") is not None:body+=f"Simulated net P&L USD {p['pnl']:.2f}\n"
        body+="Sampled quote simulation only. No broker order or actual fill."
        payload={"kind":"broker_paper_"+kind,"symbol":learning.symbol(),"event":p}
    result,error=await deliver(key,"XAUUSD",payload,body,token,chat)
    if result not in ("sent","duplicate","previous_attempt"):raise feed.FeedError("BrokerTelegramDeliveryFailed")
async def market_loop():
    global RADAR,DIAGNOSTIC
    last_slot=None;verified_slot=None;full_slot=None
    while True:
        try:
            now=feed.now();slot=int(now.timestamp())//300
            quarter=slot//3
            if slot!=last_slot:
                last_slot=slot
                await refresh_prices(full=full_slot!=quarter)
                full_slot=quarter
                verified_slot=slot
            if verified_slot!=slot:
                # Do not revive a setup from previously stored data after a
                # failed live refresh; wait for the next bounded slot.
                await asyncio.sleep(30);continue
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
            if candidate:
                from app.services import broker_session_calendar as calendar
                if calendar.status(learning.symbol(),feed.now())["state"] in ("reviewed_closed","review_required"):candidate=None
            event=await asyncio.to_thread(paper.tick,quote,candidate)
            if candidate and event and event[1]=="opened" and event[2].get("policy_id")==candidate.get("policy_id") and event[2].get("accuracy_gate"):await notify(candidate={**candidate,"accuracy_gate":True,"entry":event[2]["entry"]})
            if event:await notify(event=event)
        except asyncio.CancelledError:raise
        except Exception as exc:DIAGNOSTIC=str(exc) if isinstance(exc,feed.FeedError) else type(exc).__name__
        await asyncio.sleep(10)
async def practice_loop():
    # Separate from primary alerts and their network round trips.
    global DIAGNOSTIC
    while True:
        try:
            quote=stream.snapshot()["quotes"].get(learning.symbol())
            # Separate practice account; no research events reach notify().
            from app.services import gold_practice_lane as practice
            from app.services import broker_session_calendar as calendar
            from app.services import gold_practice_diagnostics as diagnostics
            now=feed.now();practice_candidates=[]
            decisions=list(RADAR.get("practice_decisions",[]))
            closed=calendar.status(learning.symbol(),now)["state"] in ("reviewed_closed","review_required")
            for raw in RADAR.get("practice_candidates",[]):
                reason="session_closed_or_unreviewed" if closed else "setup_expired" if now>=feed.parse(raw["expires_at"]) else diagnostics.quote_reason(raw,quote,now)
                if reason:
                    decisions.append(diagnostics.identify(raw,reason));continue
                checked=radar.qualify(raw,quote,now)
                if checked:
                    checked["expires_at"]=min(checked["expires_at"],raw["expires_at"])
                    practice_candidates.append(checked)
                else:
                    decisions.append(diagnostics.identify(raw,"quote_revalidation_failed"))
            decisions.extend(await asyncio.to_thread(practice.tick,quote,practice_candidates) or [])
            selected={(p["model"],p["side"],p["confirmed_at"]) for p in RADAR.get("qualified",[])}
            for raw in RADAR.get("candidates",[]):
                if (raw["model"],raw["side"],raw["confirmed_at"]) not in selected:
                    decisions.append(diagnostics.identify(raw,RADAR.get("validation",{}).get("model_state") if RADAR.get("state")=="model_abstained" else RADAR.get("state","not_selected"),"qualified"))
            if not decisions:
                decisions=[diagnostics.identify({},RADAR.get("state","unavailable"))]
            await asyncio.to_thread(diagnostics.persist,decisions,now)
        except asyncio.CancelledError:raise
        except Exception as exc:DIAGNOSTIC="practice:"+type(exc).__name__
        await asyncio.sleep(10)
async def incremental_loop():
    from app.services import gold_incremental_research as incremental,gold_exploratory_research as exploratory
    while True:
        await incremental.refresh()
        await exploratory.refresh()
        await asyncio.sleep(900)
def start():
    if enabled() and not TASKS:TASKS.extend([asyncio.create_task(market_loop()),asyncio.create_task(paper_loop()),asyncio.create_task(practice_loop()),asyncio.create_task(incremental_loop())])
async def stop():
    for t in TASKS:t.cancel()
    if TASKS:await asyncio.gather(*TASKS,return_exceptions=True)
    TASKS.clear()
def status():return {"enabled":enabled(),"alerts_enabled":get_settings().tickerall_broker_alerts_enabled,"diagnostic":DIAGNOSTIC,"radar":RADAR}
