"""Private MT5 demo feed; GET-only provider client, no trading capability."""
import asyncio
from datetime import datetime,timezone,timedelta
from hashlib import sha256
from math import isfinite
import re
import httpx
from app.config import get_settings
from app.database import get_supabase
BASE="https://api.tickerall.com"
FRAMES={"M1":60,"M5":300,"M15":900,"M30":1800,"H1":3600,"H4":14400,"D1":86400,"W1":604800,"MN1":34*86400}
DAYS={"M1":7,"M5":30,"M15":180,"M30":90,"H1":365,"H4":730,"D1":1825,"W1":1825,"MN1":1825}
WINDOW={"M1":1,"M5":3,"M15":7,"M30":14,"H1":30,"H4":90,"D1":180,"W1":365,"MN1":365}
ORDER=("M15","M5","H1","H4","D1","M1","M30","W1","MN1")
LOCK=asyncio.Lock()
class FeedError(Exception):pass
def now():return datetime.now(timezone.utc)
def iso(t):return t.isoformat()
def parse(t):
    d=datetime.fromisoformat(t.replace("Z","+00:00"))
    if d.tzinfo is None:raise FeedError("UnknownTimeBasis")
    return d.astimezone(timezone.utc)
def configured():
    s=get_settings()
    return s.tickerall_enabled and bool(s.tickerall_api_key) and bool(re.fullmatch(r"[A-Za-z0-9_-]{1,128}",s.tickerall_account_id))
def symbols():
    s=get_settings();vals=[s.tickerall_gold_symbol.strip()] if s.tickerall_gold_symbol.strip() else []
    if any(len(x)>80 or not x.isprintable() for x in vals) or len(set(vals))!=len(vals):raise FeedError("InvalidSymbolMapping")
    return vals
def dataset():return sha256(("tickerall:mt5:"+get_settings().tickerall_account_id).encode()).hexdigest()
def path(suffix):return "/v1/accounts/"+get_settings().tickerall_account_id+"/"+suffix
async def get(path,params=None):
    if not configured():raise FeedError("ConfigurationRequired")
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(40,connect=8),follow_redirects=False) as client:
            r=await client.get(BASE+path,params=params,headers={"Authorization":"Bearer "+get_settings().tickerall_api_key})
        if r.status_code!=200:raise FeedError("HTTPStatus"+str(r.status_code))
        return r.json()
    except FeedError:raise
    except Exception as exc:raise FeedError(type(exc).__name__) from None
async def account(require_hot=True):
    rows=await get("/v1/accounts")
    if not isinstance(rows,list):raise FeedError("InvalidAccountRoster")
    a=next((x for x in rows if isinstance(x,dict) and x.get("id")==get_settings().tickerall_account_id),None)
    if not a or a.get("isDemo") is not True or a.get("broker")!="mt5":raise FeedError("VerifiedMT5DemoRequired")
    if require_hot and a.get("hot") is not True:raise FeedError("BrokerSessionCold")
    return {"demo":True,"broker":"mt5","hot":a.get("hot") is True}
async def discover():
    a=await account();data=await get(path("symbols"));names=data.get("symbols")
    if not isinstance(names,list) or not names or not all(isinstance(x,str) and 0<len(x)<=80 and x.isprintable() for x in names):raise FeedError("InvalidSymbolCatalog")
    catalog=sorted(set(names))
    return {"account":a,"symbols":catalog[:10000],"configured_symbols":symbols(),"missing_symbols":[x for x in symbols() if x not in catalog]}
async def verify_symbol(symbol):
    if symbol not in symbols():raise FeedError("SymbolNotConfigured")
    d=await discover()
    if symbol not in d["symbols"]:raise FeedError("SymbolNotOnBroker")
def finite(v):
    if isinstance(v,bool):raise FeedError("InvalidNumber")
    x=float(v)
    if not isfinite(x):raise FeedError("InvalidNumber")
    return x
def normalize(payload,symbol,frame,start,end,as_of):
    if not isinstance(payload,dict) or payload.get("symbol")!=symbol or payload.get("timeframe")!=frame:raise FeedError("ResponseIdentityMismatch")
    if payload.get("timeBasis","utc").lower()!="utc":raise FeedError("UnknownTimeBasis")
    rows=payload.get("candles")
    if not isinstance(rows,list) or len(rows)>3000 or payload.get("count")!=len(rows):raise FeedError("InvalidCandleCount")
    if type(payload.get("truncated")) is not bool or payload.get("coverage") not in ("complete","partial","floor"):raise FeedError("MissingCoverage")
    found={}
    for r in rows:
        stamp=r["timestamp"]
        if type(stamp) not in (int,float) or not isfinite(stamp) or int(stamp)!=stamp:raise FeedError("InvalidTimestamp")
        t=datetime.fromtimestamp(stamp,timezone.utc)
        if t<start or t>end or t>as_of:raise FeedError("OutOfRangeTimestamp")
        vals={k:finite(r[k]) for k in ("open","high","low","close")}
        if min(vals.values())<=0 or not vals["low"]<=min(vals["open"],vals["close"])<=max(vals["open"],vals["close"])<=vals["high"]:raise FeedError("InvalidOHLC")
        volume=r.get("tickVolume");spread=r.get("spread")
        if volume is not None and (type(volume) not in (int,float) or not isfinite(volume) or int(volume)!=volume or volume<0):raise FeedError("InvalidVolume")
        spread=finite(spread) if spread is not None else None
        if spread is not None and spread<0:raise FeedError("InvalidSpread")
        b={"bar_start":iso(t),**vals,"tick_volume":int(volume) if volume is not None else None,"spread":spread}
        if t in found and found[t]!=b:raise FeedError("ConflictingDuplicates")
        found[t]=b
    # Preserve broker-native UTC opens. Conservative coarse-bar close buffer.
    duration=FRAMES[frame]+(2*86400 if frame in ("D1","W1") else 0)
    return [b for t,b in sorted(found.items()) if t+timedelta(seconds=duration)<=as_of]
async def request_window(symbol,frame,start,end):
    p=await get(path("candles"),{"symbol":symbol,"timeframe":frame,"from":iso(start),"to":iso(end)})
    rows=normalize(p,symbol,frame,start,end,now())
    reason=p.get("stopReason")
    return rows,{"coverage":p["coverage"],"truncated":p["truncated"],"stop_reason":reason if reason in ("floor","deadline","unsupported","error") else "other","count":len(rows),"from":iso(start),"to":iso(end)}
def store(symbol,frame,rows):
    db=get_supabase()
    for i in range(0,len(rows),250):
        db.table("broker_candles").upsert([{"dataset":dataset(),"symbol":symbol,"timeframe":frame,**r} for r in rows[i:i+250]],on_conflict="dataset,symbol,timeframe,bar_start").execute()
def filt(q,symbol,frame):return q.eq("dataset",dataset()).eq("symbol",symbol).eq("timeframe",frame)
def job(symbol,frame):
    rows=filt(get_supabase().table("broker_history_jobs").select("*"),symbol,frame).limit(1).execute().data
    return rows[0] if rows else None
def claim(symbol,frame):
    db=get_supabase();row=job(symbol,frame)
    if not row:
        t=now()
        db.table("broker_history_jobs").upsert({"dataset":dataset(),"symbol":symbol,"timeframe":frame,"target_start":iso(t-timedelta(days=DAYS[frame])),"anchor_at":iso(t),"cursor_at":iso(t),"status":"pending"},on_conflict="dataset,symbol,timeframe",ignore_duplicates=True).execute()
        row=job(symbol,frame)
    if row["status"] in ("complete","floor") or (row["lease_until"] and parse(row["lease_until"])>now()):return None
    rows=filt(db.table("broker_history_jobs").update({"status":"running","revision":row["revision"]+1,"lease_until":iso(now()+timedelta(minutes=3)),"updated_at":iso(now())}),symbol,frame).eq("revision",row["revision"]).execute().data
    return rows[0] if rows else None
def finish(row,values):
    saved=filt(get_supabase().table("broker_history_jobs").update({**values,"lease_until":None,"updated_at":iso(now())}),row["symbol"],row["timeframe"]).eq("revision",row["revision"]).execute()
    if not saved.data:raise FeedError("HistoryLeaseLost")
async def backfill(symbol,frame):
    if frame not in FRAMES:raise FeedError("InvalidTimeframe")
    async with LOCK:
        await verify_symbol(symbol)
        row=await asyncio.to_thread(claim,symbol,frame)
        if not row:return {"state":"complete_or_busy"}
        end=parse(row["cursor_at"]);target=parse(row["target_start"]);days=WINDOW[frame]
        old=row.get("last_result") or {}
        if old.get("truncated") and old.get("stop_reason")=="deadline":days=max(1/24,min(days,float(old.get("window_days",days))/2))
        start=max(target,end-timedelta(days=days))
        try:
            bars,report=await request_window(symbol,frame,start,end);report["window_days"]=days
            await asyncio.to_thread(store,symbol,frame,bars)
            if report["truncated"]:status="floor" if report["stop_reason"]=="floor" else "partial";cursor=end
            elif report["coverage"]=="complete":status="complete" if start<=target else "pending";cursor=start
            else:status="partial";cursor=end
            await asyncio.to_thread(finish,row,{"status":status,"cursor_at":iso(cursor),"last_result":report})
            return {"state":status,**report}
        except Exception as exc:
            error=str(exc) if isinstance(exc,FeedError) else type(exc).__name__
            await asyncio.to_thread(finish,row,{"status":"failed","last_result":{"error":error}})
            return {"state":"failed","asset_errors":{"tickerall":error}}
async def recent(symbol,frame):
    if frame not in FRAMES:raise FeedError("InvalidTimeframe")
    async with LOCK:
        await verify_symbol(symbol);end=now()
        days={"M1":1,"M5":2,"M15":4,"M30":4,"H1":7,"H4":14,"D1":14,"W1":60,"MN1":150}[frame]
        bars,report=await request_window(symbol,frame,end-timedelta(days=days),end)
        await asyncio.to_thread(store,symbol,frame,bars)
        return {"state":"partial" if report["truncated"] or report["coverage"]!="complete" else "updated",**report}
def history(symbol,frame):
    if not configured() or symbol not in symbols() or frame not in FRAMES:raise FeedError("ConfigurationRequired")
    rows=filt(get_supabase().table("broker_candles").select("bar_start,open,high,low,close,tick_volume,spread"),symbol,frame).order("bar_start",desc=True).limit(600).execute().data
    j=job(symbol,frame)
    return {"symbol":symbol,"timeframe":frame,"bars":[{"datetime":r.pop("bar_start"),**r} for r in reversed(rows)],"job":{k:v for k,v in j.items() if k not in ("dataset","lease_until")} if j else None}
def jobs():
    if not configured():return []
    rows=get_supabase().table("broker_history_jobs").select("symbol,timeframe,status,target_start,cursor_at,anchor_at,last_result,updated_at").eq("dataset",dataset()).limit(18).execute().data
    return [r for r in rows if r["symbol"] in symbols()]
async def scheduled():
    if not configured() or not get_settings().tickerall_history_enabled:return {"state":"disabled","asset_errors":{}}
    syms=symbols()
    if not syms:return {"state":"mapping_required","asset_errors":{}}
    # One rotating bounded backfill per invocation. Recent catch-up is a
    # separate bounded request, only every other hour, so no large job.
    slot=int(now().timestamp())//3600
    try:
        if slot%4==0:return await recent(syms[0],"M15")
        if slot%4 in (1,2):return await backfill(syms[0],"M15")
        pairs=[(a,f) for f in ORDER for a in syms];a,f=pairs[(slot//4)%len(pairs)]
        return await backfill(a,f)
    except FeedError as exc:return {"state":"blocked","asset_errors":{"tickerall":str(exc)}}
