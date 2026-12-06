"""Explicit account linking; existing server-only destination state, no new grants."""
import secrets,hashlib
from datetime import datetime,timezone,timedelta
from hmac import compare_digest
from app.services import telegram_research_state as store
from app.services.telegram_alert_service import configuration,valid_config
from app.services.signal_lifecycle_service import destination_hash

def scope():
    enabled,token,chat=configuration()
    if not enabled or not valid_config(token,chat) or not chat.isdigit():raise ValueError("Private Telegram not configured")
    return destination_hash(token,chat)

def issue(user):
    code=secrets.token_urlsafe(24);now=datetime.now(timezone.utc)
    def update(s):
        if s.get("linked_user") and s["linked_user"]!=user:raise ValueError("Destination already linked")
        s["pair"]={"user":user,"hash":hashlib.sha256(code.encode()).hexdigest(),"expires":(now+timedelta(minutes=5)).isoformat()}
    store.change(scope(),update)
    return code

def pair(destination,code):
    if len(code)!=32:return False
    now=datetime.now(timezone.utc);digest=hashlib.sha256(code.encode()).hexdigest()
    def update(s):
        p=s.get("pair") or {}
        if not p or datetime.fromisoformat(p["expires"])<=now or not compare_digest(p["hash"],digest):return False
        if s.get("linked_user") not in (None,p["user"]):return False
        s["linked_user"]=p["user"];s["pair"]=None;s["memory"]=True;s["history"]=[]
        return True
    return store.change(destination,update)

def status(user):
    rev,s=store.load(scope())
    linked=s.get("linked_user")==user
    return {"linked":linked,"memory":bool(s["memory"]) if linked else False,"revision":rev if linked else None,"messages":s["history"] if linked and s["memory"] else []}

def unlink(user):
    def update(s):
        if (s.get("pair") or {}).get("user")==user:s["pair"]=None
        if s.get("linked_user")==user:
            s.update(linked_user=None,pair=None,memory=False,history=[])
    store.change(scope(),update)

def publish(user,revision,messages):
    destination=scope();current,s=store.load(destination)
    if s.get("linked_user")!=user or not s["memory"]:raise PermissionError()
    if current!=revision:return False
    if len(messages)>12 or any(m["role"] not in ("user","assistant") or not 1<=len(m["content"])<=2000 for m in messages):raise ValueError("Invalid history")
    s["history"]=messages
    return store.save(destination,current,s)
