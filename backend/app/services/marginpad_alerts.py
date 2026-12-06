"""Opt-in, model-specific NAS100 research notifications, never execution."""
from datetime import timedelta
from app.config import get_settings
from app.services import marginpad_service as mp,marginpad_validation as validation
from app.services.telegram_alert_service import configuration,valid_config,deliver
from app.services.signal_lifecycle_service import destination_hash
from app.services.nasdaq_policy_ledger import COST
from app.services.tickerall_service import parse
from app.services.research_news_guard import check

def quote_valid(signal,quote,now):
    if quote.get("state")!="recent" or not quote.get("as_of"):return False
    try:
        if not timedelta(0)<=now-parse(quote["as_of"])<=timedelta(seconds=30) or now>=parse(signal["expires_at"]):return False
        p=float(quote["price"]);entry=float(signal["entry"]);limit=float(signal["entry_limit"]);stop=float(signal["stop"]);target=float(signal["targets"][0]["price"])
        side=1 if signal["direction"]=="long" else -1
        if not min(entry,limit)<=p<=max(entry,limit):return False
        risk=side*(p-stop)+COST*p;reward=side*(target-p)-COST*p
        return side*(p-stop)>0 and risk>0 and reward/risk>=1.5
    except (ValueError,KeyError,TypeError):return False

async def notify(version,signal,evidence):
    enabled,token,chat=configuration()
    if not (get_settings().marginpad_validated_alerts_enabled and enabled and valid_config(token,chat)):return {"state":"disabled"}
    if evidence.get("policy")!=version or evidence.get("eligible") is not True or (evidence.get("monitor") or {}).get("alert_allowed") is not True:return {"state":"evidence_gate"}
    if not evidence.get("regimes",{}).get(signal.get("entry_regime"),{}).get("eligible"):return {"state":"regime_evidence_gate"}
    import asyncio
    if await asyncio.to_thread(validation.pinned)!=version:return {"state":"policy_changed"}
    if not (await check(mp.now()))["allowed"]:return {"state":"calendar_gate"}
    from app.services import broker_session_calendar as calendar
    if calendar.status(mp.symbol(),mp.now(),"marginpad")["state"] in ("reviewed_closed","review_required"):return {"state":"session_calendar_gate"}
    quote=await mp.quote()
    if not quote_valid(signal,quote,mp.now()):return {"state":"quote_gate"}
    if await asyncio.to_thread(validation.pinned)!=version:return {"state":"policy_changed"}
    key="marginpad:validated:"+version+":"+signal["quote_at"]+":"+destination_hash(token,chat)[:16]
    text=(f"MACRO INTELLIGENCE AI\nNasdaq · validated research alert\n────────────────────\n\n"
          f"NAS100 index reference | {signal['direction'].upper()}\n"
          f"• Sampled reference: {quote['price']:.2f}\n• Entry zone: {min(signal['entry'],signal['entry_limit']):.2f}–{max(signal['entry'],signal['entry_limit']):.2f}\n"
          f"• Invalidation: {signal['stop']:.2f}\n• Target: {signal['targets'][0]['price']:.2f}\n\n"
          f"EVIDENCE\n• {evidence['attempts']} resolved prospective attempts; target rate {100*evidence['target_rate']:.1f}%\n"
          f"• Wilson lower bound {100*evidence['wilson_lower']:.1f}%\n• Observed at {quote['as_of']}\n"
          "Research only. MarginPad NAS100 is not CME NQ; no executable quote, fill, or guaranteed return.")
    state,error=await deliver(key,"NQ",{"kind":"marginpad_validated_research","policy":version,"signal":signal},text,token,chat)
    return {"state":state,"asset_errors":{"marginpad_alert":error or "DeliveryFailed"} if state not in ("sent","duplicate","previous_attempt") else {}}
