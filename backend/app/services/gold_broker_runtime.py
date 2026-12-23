"""Optional awake-process research loop. No webhook and no session mutation."""
import asyncio
from datetime import timedelta
from app.config import get_settings
from app.services import tickerall_service as feed,tickerall_stream as stream,gold_broker_learning as learning,gold_broker_radar as radar,gold_broker_paper as paper
from app.services.telegram_alert_service import configuration,valid_config,deliver
from app.services.signal_lifecycle_service import destination_hash
TASKS=[];RADAR={"state":"disabled","qualified":[],"candidates":[]};DIAGNOSTIC=None
def enabled():return feed.configured() and bool(learning.symbol()) and get_settings().tickerall_live_research_enabled


class RefreshFailure(feed.FeedError):
    def __init__(self, frame, reason):
        self.frame = frame
        self.reason = reason
        super().__init__(f"{frame}_{reason}")


def failure_code(exc):
    # Only persist fixed categories. Provider messages can contain remote data.
    if isinstance(exc, RefreshFailure):
        return exc.reason
    if isinstance(exc, feed.FeedError):
        code = str(exc)
        if code == "BrokerReconnectCooldown":
            code = feed.RECOVERY.get("last_error") or code
        reconnect = {
            "BrokerReconnectHTTP422": "reconnect_422_unknown",
            "BrokerReconnectAccountInvalid": "reconnect_account_invalid",
            "BrokerReconnectServerNotFound": "reconnect_server_not_found",
            "BrokerReconnectDiscoveryFailed": "reconnect_discovery_failed",
            "BrokerReconnectUnreachable": "reconnect_unreachable",
            "BrokerReconnectAccountNotReady": "reconnect_not_ready",
        }
        if code in reconnect:
            return reconnect[code]
        if code in {"HTTPStatus429", "ProviderRateCooldown", "BrokerReconnectRateLimited"}:
            return "rate_limited"
        if code in {"BrokerMarketClosed", "BrokerSessionCold", "BrokerReconnectCooldown",
                    "BrokerReconnectNotConfirmed", "HTTPStatus409"}:
            return "session_unavailable"
        if code == "HistoryRetryPending":
            return "history_retry_pending"
        if code in {"HTTPStatus503", "HistoryUnavailable503", "HistoryTimeout503",
                    "HistoryUnreachable503", "HistoryBrokerUnreachable503", "HistoryBusy503", "HistoryTimeout504"}:
            return "service_unavailable"
        if code in {"ReadTimeout", "ConnectTimeout", "ConnectError", "ReadError",
                    "RemoteProtocolError"} or code.startswith("HTTPStatus5"):
            return "transport_error"
        return "provider_rejected"
    return "storage_or_scan_error"


async def collect_frame(symbol, frame, hours, compact=False):
    end = feed.now()
    duration = timedelta(seconds=feed.FRAMES[frame])
    start = end - (duration * 6 if compact else timedelta(hours=hours))
    rows, report = await feed.request_window(symbol, frame, start, end)
    if rows:
        await asyncio.to_thread(feed.store, symbol, frame, rows)
    if report["truncated"] or report["coverage"] != "complete":
        raise RefreshFailure(frame, "partial_history")
    if not rows or not timedelta(0) <= end - feed.parse(rows[-1]["bar_start"]) - duration < duration:
        raise RefreshFailure(frame, "late_candle")


async def refresh_prices(full=True, recovering=False):
    """Retry only the failed frame once, within the same five-minute slot."""
    t = feed.now()
    symbol = learning.symbol()
    slot = int(t.timestamp()) // 300
    # A reconnect can span more than the normal 3h lookback. Refill the
    # same account's native candles, never old setups, on the recovery scan.
    windows = {"M5": 8 if recovering else 3}
    if full:
        windows["M15"] = 8 if recovering else 6
        if recovering or t.minute < 15:
            windows["H1"] = 24
        if recovering or (t.hour % 4 == 0 and t.minute < 15):
            windows["H4"] = 72
    async with feed.LOCK:
        await feed.verify_symbol(symbol)
    for frame, hours in windows.items():
        for attempt in range(2):
            if int(feed.now().timestamp()) // 300 != slot:
                raise RefreshFailure(frame, "slot_changed")
            try:
                async with feed.LOCK:
                    await collect_frame(symbol, frame, hours, compact=bool(attempt))
                break
            except feed.FeedError as exc:
                reason = failure_code(exc)
                # HTTP and transport failures already received a retry in get().
                if (attempt or feed.history_remaining() or reason not in {"partial_history", "late_candle"}
                        or feed.read_retry_remaining() or feed.retry_remaining()):
                    raise RefreshFailure(frame, reason) from None
                # Allow the just-closed candle to be published. Release the feed lock.
                await asyncio.sleep(12)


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
def idle_reason(reason, now, calendar_state, fresh_quote):
    if calendar_state == "reviewed_closed":
        return "reviewed_closed"
    # A weekend without a recent tick is not proof of a scheduled closure.
    if (calendar_state == "unknown" and now.weekday() in (5, 6)
            and not fresh_quote and reason == "M5_late_candle"):
        return "weekend_no_fresh_m5"
    return reason


async def market_loop():
    from app.services import broker_session_calendar as calendar
    global RADAR,DIAGNOSTIC
    last_slot=None;verified_slot=None;full_slot=None;outage_start=None
    while True:
        try:
            now=feed.now();slot=int(now.timestamp())//300
            if calendar.status(learning.symbol(), now)["state"] == "reviewed_closed":
                RADAR = {"state": "reviewed_closed", "qualified": [], "candidates": []}
                last_slot = verified_slot = full_slot = None
                DIAGNOSTIC = None
                await asyncio.sleep(30)
                continue
            quarter=slot//3
            if slot!=last_slot:
                last_slot=slot
                RADAR={"state":"refreshing","qualified":[],"candidates":[]}
                recovering = outage_start is not None and slot - outage_start >= 3
                await refresh_prices(full=recovering or full_slot!=quarter, recovering=recovering)
                outage_start=None
                full_slot=quarter
                verified_slot=slot
            if verified_slot!=slot:
                # Do not revive a setup from previously stored data after a
                # failed live refresh; wait for the next bounded slot.
                await asyncio.sleep(30);continue
            if int(feed.now().timestamp()) // 300 != slot:
                continue
            result=await asyncio.to_thread(radar.scan)
            if int(feed.now().timestamp()) // 300 != slot:
                continue
            RADAR=result
            DIAGNOSTIC=None
        except asyncio.CancelledError:raise
        except Exception as exc:
            if verified_slot != slot and outage_start is None:
                outage_start = slot
            phase = "scan" if verified_slot == slot else "refresh"
            if isinstance(exc, RefreshFailure):
                phase = exc.frame
            RADAR={"state":"unavailable","qualified":[],"candidates":[],
                   "failure_reason": f"{phase}_{failure_code(exc)}"}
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
            snapshot = RADAR
            decisions=list(snapshot.get("practice_decisions",[]))
            schedule = calendar.status(learning.symbol(),now)["state"]
            closed = schedule in ("reviewed_closed","review_required")
            for raw in snapshot.get("practice_candidates",[]):
                reason="session_closed_or_unreviewed" if closed else "setup_expired" if now>=feed.parse(raw["expires_at"]) else diagnostics.quote_reason(raw,quote,now)
                if reason:
                    decisions.append(diagnostics.identify(raw,reason));continue
                checked=radar.qualify(raw,quote,now)
                if checked:
                    checked["expires_at"]=min(checked["expires_at"],raw["expires_at"])
                    practice_candidates.append(checked)
                else:
                    decisions.append(diagnostics.identify(raw,"quote_revalidation_failed"))
            try:
                decisions.extend(await asyncio.to_thread(practice.tick,quote,practice_candidates) or [])
            except Exception as exc:
                DIAGNOSTIC = "practice:" + type(exc).__name__
                decisions.append(diagnostics.identify({}, "practice_account_update_failed"))
            selected={(p["model"],p["side"],p["confirmed_at"]) for p in snapshot.get("qualified",[])}
            for raw in snapshot.get("candidates",[]):
                if (raw["model"],raw["side"],raw["confirmed_at"]) in selected:
                    decisions.append(diagnostics.identify(raw, "qualified_candidate_selected", "qualified"))
                else:
                    reason = snapshot.get("state", "not_selected")
                    if reason == "model_abstained":
                        reason = snapshot.get("validation", {}).get("model_state")
                    decisions.append(diagnostics.identify(
                        {**raw, "timeframe_votes": snapshot.get("timeframe_votes", {})}, reason, "qualified"))
            if not decisions:
                if snapshot.get("state") == "refreshing":
                    await asyncio.sleep(10)
                    continue
                reason = snapshot.get("failure_reason") or snapshot.get("state", "unavailable")
                reason = idle_reason(reason, now, schedule, paper.quote_valid(quote, now))
                if reason in ("reviewed_closed", "weekend_no_fresh_m5"):
                    # Keep the underlying feed diagnosis visible on the radar.
                    # Idle polls have no setup and must not crowd out decisions.
                    await asyncio.sleep(10)
                    continue
                decisions=[diagnostics.identify({},reason)]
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
    if enabled() and not TASKS:
        from app.services import gold_continuity, gold_demo
        execution = (gold_demo.loop,) if gold_demo.selected() else (paper_loop, practice_loop)
        for worker in (market_loop, *execution, incremental_loop,
                       gold_continuity.loop, gold_continuity.repair_loop):
            TASKS.append(asyncio.create_task(worker()))
async def stop():
    for t in TASKS:t.cancel()
    if TASKS:await asyncio.gather(*TASKS,return_exceptions=True)
    TASKS.clear()
def status():return {"enabled":enabled(),"alerts_enabled":get_settings().tickerall_broker_alerts_enabled,"diagnostic":DIAGNOSTIC,"radar":RADAR}
