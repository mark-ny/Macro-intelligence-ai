"""Private bot data, service-role-only; compare-and-set prevents lost updates."""
from datetime import datetime,timezone,timedelta
from math import isfinite
from app.database import get_supabase
from app.services.signal_lifecycle_service import destination_hash
from app.services import assistant_research as research

def default():return {"watchlist":list(research.ASSETS),"briefings":False,"eventreminders":False,"marketwatch":False,"quiet":None,"memory":False,"history":[],"alerts":[],"journal":[],"last_brief":{}}
def load(scope):
    rows=get_supabase().table("telegram_research_state").select("revision,state").eq("destination_hash",scope).limit(1).execute().data
    return (rows[0]["revision"],{**default(),**rows[0]["state"]}) if rows else (None,default())
def save(scope,revision,state):
    table=get_supabase().table("telegram_research_state")
    values={"state":state,"updated_at":datetime.now(timezone.utc).isoformat(),"revision":0 if revision is None else revision+1}
    result=table.upsert({"destination_hash":scope,**values},on_conflict="destination_hash",ignore_duplicates=True).execute() if revision is None else table.update(values).eq("destination_hash",scope).eq("revision",revision).execute()
    return bool(result.data)
def change(scope,fn):
    for _ in range(3):
        revision,state=load(scope);result=fn(state)
        if save(scope,revision,state):return result
    raise RuntimeError("StateConflict")

def quiet(state,now):
    q=state.get("quiet")
    if not q:return False
    # explicit UTC; wrap through midnight.
    a,b=q;h=now.hour
    return a<=h<b if a<b else h>=a or h<b

def crossing(alert,rows,now):
    """Only adjacent completed M15 bars, fresh, after creation; skip gaps."""
    if alert.get("status")!="armed":return None
    bars=research.completed(rows,now,15)
    for a,b in zip(bars,bars[1:]):
        t=research.gold.parse(b["datetime"])+timedelta(minutes=15)
        if t<=research.gold.parse(alert["created"]) or t<=research.gold.parse(alert["last_at"]) or now-t>timedelta(minutes=45):continue
        if research.gold.parse(b["datetime"])-research.gold.parse(a["datetime"])!=timedelta(minutes=15):continue
        x,y=a["close"],b["close"];level=alert["level"]
        if (alert["direction"]=="above" and x<level<=y) or (alert["direction"]=="below" and x>level>=y):
            return {"at":t.isoformat(),"close":y,"previous":x}
    return None

def add_alert(state,asset,direction,level,uid,now):
    if asset not in research.ASSETS or direction not in ("above","below") or not isfinite(level) or not 0<level<=1e9:raise ValueError("Invalid price alert")
    if len(state["alerts"])>=20:raise ValueError("Maximum 20 alert slots; remove one first")
    ident=str(uid)
    if any(a["id"]==ident for a in state["alerts"]):return ident
    stamp=now.isoformat()
    state["alerts"].append({"id":ident,"asset":asset,"direction":direction,"level":level,"created":stamp,"last_at":stamp,"status":"armed"})
    return ident

def append_journal(state,uid,note,now):
    if not note.strip() or len(note)>500:raise ValueError("Journal note must be 1–500 characters")
    if not any(r["id"]==str(uid) for r in state["journal"]):
        state["journal"]=[*state["journal"][-39:],{"id":str(uid),"at":now.isoformat(),"note":note}]
    return "Journal note saved (self-reported, not a verified trade)."

def persist_history(scope,messages):
    def update(state):
        if state["memory"] and not state.get("linked_user"):state["history"]=[{"role":m["role"],"content":m["content"][:2000]} for m in messages[-12:] if m["role"] in ("user","assistant")]
    change(scope,update)

def clear_history(scope):
    change(scope,lambda s:s.update(history=[]))
