"""Durable local Groq budgets, independent of OpenRouter.
Uses the existing service-role-only CAS state with a separate namespace.
No recordings, transcripts or credentials are stored here.
"""
from hashlib import sha256
from datetime import datetime,timezone
from app.services import telegram_research_state as store, chat_service

SCOPE=sha256(b"macro:groq-voice-quota:v1").hexdigest()
LIMITS={"stt":(100,10,7200,1800),"tts":(30,6,6000,1200)}

def snapshot(events,kind,now):
    day,minute,units_day,units_hour=LIMITS[kind]
    active=[e for e in events if 0<=now-e[0]<86400]
    return active,{"remaining_day":max(0,day-len(active)),
        "remaining_minute":max(0,minute-sum(now-e[0]<60 for e in active)),
        "remaining_units_day":max(0,units_day-sum(e[1] for e in active)),
        "remaining_units_hour":max(0,units_hour-sum(e[1] for e in active if now-e[0]<3600))}

def reserve(kind,units):
    if kind not in LIMITS or type(units) is not int or units<1:raise ValueError("Invalid quota reservation")
    now=datetime.now(timezone.utc).timestamp()
    def update(s):
        ledger=s.setdefault("groq_voice_events",{})
        active,remaining=snapshot(ledger.get(kind,[]),kind,now)
        if not remaining["remaining_day"] or not remaining["remaining_minute"] or units>min(remaining["remaining_units_day"],remaining["remaining_units_hour"]):
            raise chat_service.ChatRateLimited()
        ledger[kind]=[*active,[now,units]]
    store.change(SCOPE,update)

def report():
    now=datetime.now(timezone.utc).timestamp()
    _,s=store.load(SCOPE)
    ledger=s.get("groq_voice_events",{})
    return {k:snapshot(ledger.get(k,[]),k,now)[1] for k in LIMITS}
