"""Private MT5 demo feed; GET-only provider client, no trading capability."""
import asyncio,time
from uuid import uuid4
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
RECENT_DAYS={"M1":1,"M5":2,"M15":4,"M30":4,"H1":7,"H4":14,"D1":14,"W1":60,"MN1":150}
REPAIR_ORDER=("M5","M1","M15","M30","H1","H4","D1","W1","MN1")
LOCK=asyncio.Lock()
RECONNECT_LOCK=asyncio.Lock()
RECOVERY={"state":"idle","next_attempt":0.,"failures":0,"last_error":None,"last_attempt_at":None,"last_connected_at":None}
ROSTER_LOCK=asyncio.Lock()
ROSTER_CACHE={"account":None,"checked":-1e9}
ROSTER_TTL=15
GET_COOLDOWN={"until":0.}
def read_retry_remaining():
    from math import ceil
    return max(0,ceil(GET_COOLDOWN["until"]-time.monotonic()))
def recovery_status():
    s=get_settings()
    return {"history_retry_after_seconds":history_remaining(),"history_last_error":HISTORY_LAST_ERROR,"enabled":getattr(s,"tickerall_auto_reconnect_enabled",False),"credential_configured":bool(getattr(s,"tickerall_demo_investor_password","")),"operator_guidance":"Verify investor-only API key access and exact demo login/server in Render; reconnect the same demo in TickerAll if authorization is rejected." if RECOVERY.get("state")=="operator_action_required" else None,"durable_recovery_enabled":bool(getattr(s,"tickerall_durable_recovery_enabled",False)),"session_login_configured":bool(getattr(s,"tickerall_demo_login","") and getattr(s,"tickerall_demo_server","")),"state":RECOVERY["state"],"retry_after_seconds":retry_remaining(),"last_error":RECOVERY.get("last_error"),"last_attempt_at":RECOVERY.get("last_attempt_at"),"last_connected_at":RECOVERY.get("last_connected_at"),"failures":RECOVERY["failures"],"read_retry_after_seconds":read_retry_remaining()}
def retry_remaining():
    from math import ceil
    return max(0,ceil(RECOVERY["next_attempt"]-time.monotonic()))
def retry_delay(default):
    return max(default,min(3600,max(retry_remaining(),read_retry_remaining())))
def connected():
    RECOVERY.update(state="connected",failures=0,next_attempt=0.,last_error=None,last_connected_at=iso(now()))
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
    if not getattr(s,"marginpad_enabled",False) and s.tickerall_nasdaq_research_enabled and s.tickerall_nasdaq_symbol.strip():vals.append(s.tickerall_nasdaq_symbol.strip())
    if any(len(x)>80 or not x.isprintable() for x in vals) or len(set(vals))!=len(vals):raise FeedError("InvalidSymbolMapping")
    return vals
def dataset():return sha256(("tickerall:mt5:"+get_settings().tickerall_account_id).encode()).hexdigest()
def path(suffix):return "/v1/accounts/"+get_settings().tickerall_account_id+"/"+suffix
# Candle history has a separate upstream connection. Its backoff must
# neither block live quotes nor trigger a demo-account reconnect.
HISTORY_UNTIL = 0.0
HISTORY_LAST_ERROR = None


def history_wait(response):
    from email.utils import parsedate_to_datetime
    from math import ceil
    raw = getattr(response, "headers", {}).get("Retry-After", "")
    try:
        seconds = int(raw)
    except (ValueError, TypeError):
        try:
            seconds = ceil((parsedate_to_datetime(raw) - now()).total_seconds())
        except (TypeError, ValueError, OverflowError, AttributeError):
            seconds = 5
    return max(5, min(86400, seconds))


def history_remaining():
    from math import ceil
    return max(0, ceil(HISTORY_UNTIL - time.monotonic()))


def lookback_retry(params, at):
    """Use the same account's relative-hours mode only for near-live windows."""
    from math import ceil
    if not params or set(params) != {"symbol", "timeframe", "from", "to"}:
        return None
    start, end = parse(params["from"]), parse(params["to"])
    if params["timeframe"] not in ("M1", "M5", "M15", "M30", "H1", "H4"):
        return None
    if not (start < end and timedelta(0) <= at - end < timedelta(minutes=4)
            and end - start <= timedelta(days=3)):
        return None
    # Round outward so a slow response cannot omit the first requested open.
    hours = ceil((at - start).total_seconds() / 3600) + 1
    return {"symbol": params["symbol"], "timeframe": params["timeframe"], "hours": hours}


def history_failure(response):
    # Include only known provider identifiers. Never echo messages or URLs.
    try:
        code = response.json().get("error")
    except (ValueError, AttributeError):
        code = None
    return {"HISTORY_UNAVAILABLE": "HistoryUnavailable503",
            "HISTORY_BUSY": "HistoryBusy503",
            "EDGE_TIMEOUT": "HistoryTimeout503",
            "EDGE_UNREACHABLE": "HistoryUnreachable503",
            "BROKER_UNREACHABLE": "HistoryBrokerUnreachable503"}.get(
                code if isinstance(code, str) else "", "HTTPStatus503")


async def get(path,params=None):
    global HISTORY_UNTIL, HISTORY_LAST_ERROR
    history = path.endswith("/candles")
    retry_params = None
    if not configured():raise FeedError("ConfigurationRequired")
    if read_retry_remaining():raise FeedError("ProviderRateCooldown")
    try:
        if history and history_remaining():
            raise FeedError("HistoryRetryPending")
        # One bounded retry on transient transport/5xx, never quota/auth errors.
        # Fresh connection on retry; no alternative instrument substitution.
        for attempt in range(2):
            try:
                # A cold MT5 history connection can take up to 110s. Keep
                # the second read short and within the backfill lease.
                timeout = 115 if history and not attempt else 30
                async with httpx.AsyncClient(timeout=httpx.Timeout(timeout,connect=8),follow_redirects=False) as client:
                    r=await client.get(BASE+path,params=retry_params or params,headers={"Authorization":"Bearer "+get_settings().tickerall_api_key})
                if r.status_code==429:
                    GET_COOLDOWN["until"]=max(GET_COOLDOWN["until"],time.monotonic()+retry_after(r))
                    raise FeedError("HTTPStatus429")
                if r.status_code==409:
                    ROSTER_CACHE.update(account=None,checked=-1e9)
                if history and r.status_code in (503, 504):
                    HISTORY_LAST_ERROR = history_failure(r) if r.status_code == 503 else "HistoryTimeout504"
                    wait = history_wait(r)
                    HISTORY_UNTIL = max(HISTORY_UNTIL, time.monotonic() + wait)
                    if attempt or wait > 12:
                        raise FeedError(HISTORY_LAST_ERROR)
                    await asyncio.sleep(wait)
                    if history_remaining():
                        raise FeedError("HistoryRetryPending")
                    if read_retry_remaining():
                        raise FeedError("ProviderRateCooldown")
                    retry_params = lookback_retry(params, now())
                    continue
                if r.status_code>=500 and attempt==0:
                    await asyncio.sleep(1);continue
                if r.status_code!=200:raise FeedError("HTTPStatus"+str(r.status_code))
                data = r.json()
                if retry_params:
                    data = trim_lookback(data, params, retry_params, now())
                if history:
                    HISTORY_LAST_ERROR = None
                return data
            except httpx.TransportError:
                if attempt:raise
                await asyncio.sleep(1)
    except FeedError:raise
    except Exception as exc:raise FeedError(type(exc).__name__) from None
async def roster_account():
    rows=await get("/v1/accounts")
    if not isinstance(rows,list):raise FeedError("InvalidAccountRoster")
    a=next((x for x in rows if isinstance(x,dict) and x.get("id")==get_settings().tickerall_account_id),None)
    if not a or a.get("isDemo") is not True or a.get("broker")!="mt5":raise FeedError("VerifiedMT5DemoRequired")
    return a

async def cached_cold_roster():
    # Only coalesce cold-account probes during an active cooldown. Hot account
    # reads and every actual reconnect still require fresh identity checks.
    async with ROSTER_LOCK:
        t=time.monotonic();old=ROSTER_CACHE.get("account")
        if retry_remaining() and old and old.get("id")==get_settings().tickerall_account_id and t-ROSTER_CACHE["checked"]<ROSTER_TTL:return old
        a=await roster_account()
        ROSTER_CACHE.update(account=a,checked=time.monotonic())
        return a

def reconnect_error(resp):
    code=None;details={}
    try:
        if len(getattr(resp,"content",b""))<=8192:
            body=resp.json()
            code=body.get("error")
            if isinstance(body.get("details"),dict):details=body["details"]
    except (ValueError,TypeError,AttributeError):pass
    if code=="BROKER_AUTH_FAILED" and details.get("reason")=="ACCOUNT_NOT_READY" and details.get("credentialRejected") is False:return "BrokerReconnectAccountNotReady"
    if code=="BROKER_AUTH_FAILED":return "BrokerReconnectCredentialRejected"
    if code=="INVESTOR_ONLY_KEY":return "BrokerReconnectInvestorRequired"
    if code in ("BROKER_ACCOUNT_HELD_BY_ANOTHER_KEY","BROKER_ACCOUNT_ALREADY_LINKED"):return "BrokerReconnectAccountScope"
    if code in ("FREE_TIER_LIVE_REJECTED","DEMO_ACCOUNT_RESERVED","TIER_ACCOUNT_CAP_REACHED"):return "BrokerReconnectPlanRejected"
    if code=="PASSWORD_CHANGE_REQUIRES_RECONNECT":return "BrokerReconnectManualChangeRequired"
    if resp.status_code in (401,403):return "BrokerReconnectAccessRejected"
    if resp.status_code==429:return "BrokerReconnectRateLimited"
    if resp.status_code==404:return "BrokerReconnectEndpointUnavailable"
    if code=="BROKER_ACCOUNT_INVALID":return "BrokerReconnectAccountInvalid"
    if code=="BROKER_NOT_FOUND":
        if details.get("discovery")=="failed":return "BrokerReconnectDiscoveryFailed"
        return "BrokerReconnectServerNotFound"
    if code=="BROKER_UNREACHABLE":return "BrokerReconnectUnreachable"
    return "BrokerReconnectHTTP"+str(resp.status_code)

def retry_after(resp):
    waits=[60]
    try:waits.append(int(resp.headers.get("Retry-After","60")))
    except (ValueError,TypeError,AttributeError):pass
    try:
        if len(getattr(resp,"content",b""))<=8192:waits.append(int(resp.json().get("details",{}).get("retryAfterSeconds",0)))
    except (ValueError,TypeError,AttributeError):pass
    return min(3600,max(waits))

def reconnect_request(s,a):
    # Explicit opt-in via the complete broker login. No fallback after a rejected
    # write. The provider's read-only/investor-only key supports /v1/sessions.
    login=getattr(s,"tickerall_demo_login","").strip()
    server=getattr(s,"tickerall_demo_server","").strip()
    payload={"password":s.tickerall_demo_investor_password}
    if not login and not server:return path("reconnect"),payload
    if not re.fullmatch(r"[0-9]{4,20}",login) or not server or len(server)>160:
        raise FeedError("BrokerReconnectIdentityConfiguration")
    if a.get("server")!=server or a.get("accountNumber")!="****"+login[-4:]:
        raise FeedError("BrokerReconnectIdentityConfiguration")
    return "/v1/sessions",{"broker":"mt5","server":server,"account":login,**payload}

def confirm_session_response(resp,s,endpoint):
    if endpoint!="/v1/sessions":return
    try:
        body=resp.json()
        if body.get("accountId")==s.tickerall_account_id and body.get("isDemo") is True:return
    except (ValueError,TypeError,AttributeError):pass
    raise FeedError("BrokerReconnectIdentityConfiguration")

async def recover():
    s=get_settings()
    if not getattr(s,"tickerall_auto_reconnect_enabled",False) or not getattr(s,"tickerall_demo_investor_password",""):
        RECOVERY.update(state="credential_or_opt_in_required",last_error="BrokerSessionCold");raise FeedError("BrokerSessionCold")
    async with RECONNECT_LOCK:
        a=await cached_cold_roster()
        if a.get("hot") is True:
            connected()
            return a
        if read_retry_remaining():raise FeedError("ProviderRateCooldown")
        if retry_remaining():
            # Keep the actual failure visible; cooldown is a safety mechanism.
            raise FeedError("BrokerReconnectCooldown")
        # Never reconnect during a confirmed closure; unknown calendars are not proof of closure.
        from app.services import broker_session_calendar as calendar
        syms=symbols() if hasattr(s,"tickerall_gold_symbol") else []
        if syms and all(calendar.status(sym,now())["state"]=="reviewed_closed" for sym in syms):
            RECOVERY.update(state="reviewed_closed",last_error=None)
            raise FeedError("BrokerMarketClosed")
        # Fresh exact-account verification immediately before the mutation.
        # cached_cold_roster never returns cached data outside active cooldown.
        lease=None
        if getattr(s,"tickerall_durable_recovery_enabled",False):
            from app.services import durable_broker_recovery as durable
            try:lease=await asyncio.to_thread(durable.claim,now())
            except Exception:raise FeedError("RecoveryPersistenceUnavailable") from None
            if not lease["claimed"]:
                RECOVERY.update(state=lease["state"] if lease["state"] in ("reconnecting","operator_action_required","retry_wait") else "retry_wait",next_attempt=time.monotonic()+lease["retry"])
                raise FeedError("BrokerReconnectCooldown")
        RECOVERY.update(state="reconnecting",next_attempt=time.monotonic()+300,last_attempt_at=iso(now()),last_error=None)
        rate_wait=0
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(25,connect=8),follow_redirects=False) as client:
                endpoint,payload=reconnect_request(s,a)
                resp=await client.post(BASE+endpoint,headers={"Authorization":"Bearer "+s.tickerall_api_key,"Idempotency-Key":str(uuid4())},json=payload)
            if resp.status_code not in (200,202):
                error=reconnect_error(resp)
                if resp.status_code in (422,429,503) or error=="BrokerReconnectAccountNotReady":rate_wait=retry_after(resp)
                if error in ("BrokerReconnectCredentialRejected","BrokerReconnectAccessRejected","BrokerReconnectEndpointUnavailable","BrokerReconnectInvestorRequired","BrokerReconnectAccountScope","BrokerReconnectPlanRejected","BrokerReconnectManualChangeRequired","BrokerReconnectAccountInvalid","BrokerReconnectServerNotFound"):
                    RECOVERY.update(state="operator_action_required",next_attempt=time.monotonic()+3600)
                raise FeedError(error)
            confirm_session_response(resp,s,endpoint)
            # Never replay a POST; confirm via read-only roster, not response.
            for attempt in range(4):
                a=await roster_account()
                ROSTER_CACHE.update(account=a,checked=time.monotonic())
                if a.get("hot") is True:
                    connected()
                    return a
                if attempt<3:await asyncio.sleep(2**(attempt+1))
            raise FeedError("BrokerReconnectNotConfirmed")
        except asyncio.CancelledError:
            RECOVERY.update(state="retry_wait",last_error="BrokerReconnectInterrupted")
            raise
        except Exception as exc:
            reason=str(exc) if isinstance(exc,FeedError) else "BrokerReconnectUnconfirmed"
            RECOVERY["failures"]+=1
            RECOVERY["last_error"]=reason
            import logging
            logging.getLogger(__name__).warning("TickerAll reconnect: %s",reason)
            if reason=="BrokerReconnectIdentityConfiguration":RECOVERY.update(state="operator_action_required",next_attempt=time.monotonic()+3600)
            if RECOVERY["state"]!="operator_action_required":
                RECOVERY.update(state="retry_wait",next_attempt=time.monotonic()+max(rate_wait,min(1800,120*2**min(RECOVERY["failures"]-1,4))))
            raise FeedError(reason) from None
        finally:
            if lease and lease.get("claimed"):
                try:await asyncio.to_thread(durable.finish,lease["token"],RECOVERY["state"],retry_remaining(),now())
                except Exception:
                    # The pre-write durable lease remains active until expiry.
                    import logging
                    logging.getLogger(__name__).warning("TickerAll durable recovery finalization unavailable")

async def account(require_hot=True):
    a=await cached_cold_roster()
    if a.get("hot") is True:connected()
    elif require_hot:a=await recover()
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
def trim_lookback(data, params, retry, at):
    """Validate the whole response before restricting it to the original window."""
    start, end = parse(params["from"]), parse(params["to"])
    frame = params["timeframe"]
    lower = at - timedelta(hours=retry["hours"], seconds=FRAMES[frame]+60)
    normalize(data, params["symbol"], frame, lower, at, at)
    if data["truncated"] or data["coverage"] != "complete":
        raise FeedError("HistoryLookbackIncomplete")
    candles = [c for c in data["candles"] if start.timestamp() <= c["timestamp"] <= end.timestamp()]
    # An empty alternate result cannot clear a failed absolute-range read.
    if not any(c["timestamp"] + FRAMES[frame] <= at.timestamp() for c in candles):
        raise FeedError("HistoryLookbackEmpty")
    return {**data, "candles": candles, "count": len(candles)}


async def request_window(symbol,frame,start,end):
    p=await get(path("candles"),{"symbol":symbol,"timeframe":frame,"from":iso(start),"to":iso(end)})
    at=now()
    rows=normalize(p,symbol,frame,start,end,at)
    if frame in ("M1","M5","M15","M30","H1") and end>=at.replace(minute=0,second=0,microsecond=0):
        # The raw response has passed identity and OHLC checks. Its current
        # bar is useful on screen but must never enter the closed-bar store.
        from app.services import tickerall_stream
        tickerall_stream.FORMING.observe_hour(symbol,frame,p["candles"],at)
    reason=p.get("stopReason")
    return rows,{"coverage":p["coverage"],"truncated":p["truncated"],"stop_reason":reason if reason in ("floor","deadline","unsupported","error","noReply","undecodable") else "other","count":len(rows),"from":iso(start),"to":iso(end)}
def preserve_spreads(rows,known):
    # A provider refresh without spread must not erase a previously observed
    # spread for exactly the same dataset, symbol, frame and candle timestamp.
    return [{**r,"spread":known.get(parse(r["bar_start"]))} if r.get("spread") is None and parse(r["bar_start"]) in known else r for r in rows]

def store(symbol,frame,rows):
    db=get_supabase()
    for i in range(0,len(rows),250):
        chunk=rows[i:i+250]
        missing=[r["bar_start"] for r in chunk if r.get("spread") is None]
        known={}
        # Bounded exact-key lookups, never borrow an adjacent candle spread.
        for j in range(0,len(missing),50):
            prior=filt(db.table("broker_candles").select("bar_start,spread"),symbol,frame).in_("bar_start",missing[j:j+50]).execute().data
            known.update({parse(r["bar_start"]):r["spread"] for r in prior if r.get("spread") is not None})
        chunk=preserve_spreads(chunk,known)
        db.table("broker_candles").upsert([{"dataset":dataset(),"symbol":symbol,"timeframe":frame,**r} for r in chunk],on_conflict="dataset,symbol,timeframe,bar_start").execute()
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
        if old.get("retry_window_days"):
            days=min(days,float(old["retry_window_days"]))
        elif (old.get("truncated") or old.get("coverage")=="partial") and old.get("stop_reason")!="floor":days=max(1/24,min(days,float(old.get("window_days",days))/2))
        elif old.get("coverage")=="complete" and old.get("window_days"):
            days=min(days,max(1/24,float(old["window_days"])*1.5))
        start=max(target,end-timedelta(days=days))
        try:
            bars,report=await request_window(symbol,frame,start,end);report["window_days"]=days
            await asyncio.to_thread(store,symbol,frame,bars)
            if report["coverage"]=="floor" or report["stop_reason"]=="floor":status="floor";cursor=end
            elif report["truncated"]:status="partial";cursor=end
            elif report["coverage"]=="complete":status="complete" if start<=target else "pending";cursor=start
            else:status="partial";cursor=end
            await asyncio.to_thread(finish,row,{"status":status,"cursor_at":iso(cursor),"last_result":report})
            return {"state":status,**report}
        except Exception as exc:
            error=str(exc) if isinstance(exc,FeedError) else type(exc).__name__
            # A failed request must not advance the cursor or reset a previously
            # reduced window to the largest possible request on the next run.
            if error in {"HistoryUnavailable503","HistoryTimeout503","HistoryTimeout504",
                         "HTTPStatus503","ReadTimeout"} and frame in ("M1","M5","M15","M30","H1","H4"):
                days=max(1/24,FRAMES[frame]/86400,days/2)
            await asyncio.to_thread(finish,row,{"status":"failed","last_result":{"error":error,"retry_window_days":days}})
            return {"state":"failed","asset_errors":{"tickerall":error}}
async def recent(symbol,frame):
    if frame not in FRAMES:raise FeedError("InvalidTimeframe")
    async with LOCK:
        await verify_symbol(symbol);end=now()
        days=RECENT_DAYS[frame]
        bars,report=await request_window(symbol,frame,end-timedelta(days=days),end)
        await asyncio.to_thread(store,symbol,frame,bars)
        return {"state":"partial" if report["truncated"] or report["coverage"]!="complete" else "updated",**report}
async def recover_recent_tail(symbol,frame,hours=2):
    """Restore the near-live edge first; historical holes remain candidates for repair."""
    if frame not in FRAMES:raise FeedError("InvalidTimeframe")
    async with LOCK:
        await verify_symbol(symbol)
        end=now()
        rows,report=await request_window(symbol,frame,end-timedelta(hours=hours),end)
        if rows:
            await asyncio.to_thread(store,symbol,frame,rows)
        errors={}
        if report["truncated"] or report["coverage"]!="complete":
            errors["tickerall"]="HistoryTailPartial"
        elif not rows:
            errors["tickerall"]="HistoryTailEmpty"
        elif not FRAMES[frame] <= (now()-parse(rows[-1]["bar_start"])).total_seconds() < 2*FRAMES[frame]:
            errors["tickerall"]="HistoryTailStale"
        return {**report,"state":"tail_pending" if errors else "tail_updated","asset_errors":errors}


def overdue_gold_tail(symbol, at):
    # Only prioritize the Gold chart during active weekday core hours. This
    # is a fetch priority, not a declaration of broker sessions or completeness.
    if symbol!=getattr(get_settings(),"tickerall_gold_symbol","").strip() or at.weekday()>=5 or not 2<=at.hour<20:
        return False
    db=get_supabase()
    data=filt(db.table("broker_candles").select("bar_start"),symbol,"M5").order("bar_start",desc=True).limit(1).execute().data
    return not data or at-parse(data[0]["bar_start"])>timedelta(hours=2)


def history(symbol,frame):
    if not configured() or symbol not in symbols() or frame not in FRAMES:raise FeedError("ConfigurationRequired")
    rows=filt(get_supabase().table("broker_candles").select("bar_start,open,high,low,close,tick_volume,spread"),symbol,frame).order("bar_start",desc=True).limit(600).execute().data
    j=job(symbol,frame)
    bars=[{"datetime":r.pop("bar_start"),**r} for r in reversed(rows)]
    candidates=repair_windows(bars,frame,now())
    return {"symbol":symbol,"timeframe":frame,"bars":bars,"job":{k:v for k,v in j.items() if k not in ("dataset","lease_until")} if j else None,
        "integrity":{"possible_gap_windows":len(candidates),"latest_completed_open":bars[-1]["datetime"] if bars else None,
        "basis":"weekday_heuristic_not_verified_session_calendar","scope":"displayed_candles","synthetic":False}}
def jobs():
    if not configured():return []
    rows=get_supabase().table("broker_history_jobs").select("symbol,timeframe,status,target_start,cursor_at,anchor_at,last_result,updated_at").eq("dataset",dataset()).limit(18).execute().data
    return [r for r in rows if r["symbol"] in symbols()]
LEARNING_FRAMES=("M15","H1","H4")
LEARNING_TARGETS={"M15":1200,"H1":300,"H4":75}
# Reserve recent higher-frame refreshes as well as backfill; otherwise the
# rotating collector can spend days on irrelevant frames while H4 is empty.
def scheduled_plan(slot,counts,states):
    phase=slot%8
    if phase in (0,2,4):
        return "recent",LEARNING_FRAMES[phase//2]
    if phase==6:
        return "repair",ORDER[(slot//8)%len(ORDER)]
    if phase==7:
        others=[f for f in ORDER if f not in LEARNING_FRAMES]
        return "backfill",others[(slot//8)%len(others)]
    eligible=[f for f in LEARNING_FRAMES if states.get(f) not in ("complete","floor")]
    if eligible:
        if any(counts.get(f,0)<LEARNING_TARGETS[f] for f in eligible):
            return "backfill",min(eligible,key=lambda f:counts.get(f,0)/LEARNING_TARGETS[f])
        return "backfill",eligible[(slot//8+phase//2)%len(eligible)]
    return "backfill",ORDER[(slot//8+phase)%len(ORDER)]

def learning_counts(symbol):
    # Recent rolling data, not lifetime counts, aligned to the learning horizon.
    db=get_supabase();cutoff=iso(now()-timedelta(days=45))
    return {f:filt(db.table("broker_candles").select("bar_start",count="exact"),symbol,f)
        .gte("bar_start",cutoff).limit(1).execute().count or 0 for f in LEARNING_FRAMES}

def gap_candidates(bars,frame,as_of):
    """Short intra-week UTC gaps only; not a broker session calendar.
    Skip weekends, overnight periods, long gaps and incomplete edge bars.
    Exact broker observations alone may repair a gap.
    """
    if frame not in LEARNING_FRAMES:raise FeedError("InvalidRepairTimeframe")
    delta=timedelta(seconds=FRAMES[frame]);out=[]
    stamps=[parse(b["datetime"]) for b in bars]
    for a,b in zip(stamps,stamps[1:]):
        diff=b-a
        if not delta<diff<=delta*5 or diff%delta or b+delta>as_of:continue
        if a.date()!=b.date() or a.weekday()>=5 or not (2<=a.hour<=b.hour<20):continue
        out.append((a+delta,b-delta))
    return out

def repair_history(symbol,frame):
    """Timestamp-only bounded scan of the native dataset, not just the displayed 600 bars."""
    db=get_supabase();rows=[];cursor=None
    # M1 can contain roughly 10k native opens in seven days. Other frames
    # use the same hard memory/query bound; a cursor avoids offset drift.
    cutoff=iso(now()-timedelta(days=DAYS[frame]))
    for _ in range(24):
        q=filt(db.table("broker_candles").select("bar_start"),symbol,frame).gte("bar_start",cutoff)
        if cursor:q=q.lt("bar_start",cursor)
        batch=q.order("bar_start",desc=True).limit(500).execute().data
        if not batch:break
        rows.extend({"datetime":r["bar_start"]} for r in batch)
        cursor=batch[-1]["bar_start"]
        if len(batch)<500:break
    return list(reversed(rows))

def repair_windows(bars,frame,as_of,intervals=None):
    """Potential recovery windows, never a claim that a broker was open.
    Query actual provider bars; do not interpolate closures or missing ticks.
    Include cross-day outages; skip isolated ordinary overnight/weekend gaps
    absent reviewed positive session evidence. Calendar frames use native dates.
    """
    if frame not in FRAMES:raise FeedError("InvalidRepairTimeframe")
    delta=timedelta(seconds=FRAMES[frame]);out=[]
    stamps=sorted({parse(b["datetime"]) for b in bars})
    for a,b in zip(stamps,stamps[1:]):
        if b+delta>as_of:continue
        if frame=="MN1":
            if (b.year-a.year)*12+b.month-a.month<=1:continue
            start,end=a+timedelta(seconds=1),b-timedelta(seconds=1)
        elif frame=="W1":
            if b-a<timedelta(days=12):continue
            start,end=a+timedelta(seconds=1),b-timedelta(seconds=1)
        elif frame=="D1":
            if b-a<=delta:continue
            day=a.date()+timedelta(days=1);missing=False
            while day<b.date():
                if day.weekday()<5:missing=True;break
                day+=timedelta(days=1)
            if not missing:continue
            start,end=a+timedelta(seconds=1),b-timedelta(seconds=1)
        else:
            if b-a<=delta or (b-a)%delta:continue
            start,end=a+delta,b-delta
            # A positive reviewed session or a weekday core-hours overlap
            # makes this worth asking the broker about; neither invents bars.
            reviewed=any(x<=end and y>start for x,y in (intervals or []))
            day=start.replace(hour=0,minute=0,second=0,microsecond=0)
            possible=False
            while day<=end:
                if day.weekday()<5 and day+timedelta(hours=2)<=end and day+timedelta(hours=20)>start:
                    possible=True;break
                day+=timedelta(days=1)
            if not reviewed and not possible:continue
        # Bound every request using the already configured provider window.
        # Intraday endpoints remain on the broker's original time grid.
        width=timedelta(days=WINDOW[frame])
        if frame not in ("D1","W1","MN1"):width-=delta
        step=delta if frame not in ("D1","W1","MN1") else timedelta(seconds=1)
        while start<=end:
            stop=min(end,start+width)
            out.append((start,stop))
            start=stop+step
    return out

def maintenance_plan(slot):
    """One extra bounded request per hourly slot, rotating all nine frames."""
    frame=REPAIR_ORDER[(slot//2)%len(REPAIR_ORDER)]
    return ("recent" if slot%2==0 else "repair"),frame

async def repair_recent_gap(symbol,frame,slot=None,*,newest=False):
    if frame not in FRAMES:raise FeedError("InvalidRepairTimeframe")
    async with LOCK:
        await verify_symbol(symbol)
        stamps=await asyncio.to_thread(repair_history,symbol,frame)
        from app.services import broker_session_calendar as calendar
        try:intervals=calendar.windows(symbol,now())
        except FeedError:intervals=None
        gaps=repair_windows(stamps,frame,now(),intervals)
        mode="operator_reviewed_plus_heuristic" if intervals is not None else "heuristic"
        if not gaps:return {"state":"no_candidate_gap","calendar_mode":mode,"asset_errors":{}}
        # Rotate candidates; never endlessly retry the first normal closure.
        index=(int(now().timestamp())//900 if slot is None else slot)%len(gaps)
        start,end=gaps[-1] if newest else gaps[index]
        delta=timedelta(seconds=FRAMES[frame])
        if newest and frame=="M5":
            # Prioritize the native bars immediately preceding the recovered
            # live edge, while keeping the emergency request near three hours.
            start=max(start,end-timedelta(hours=3)+delta)
        intraday=frame not in ("D1","W1","MN1")
        # Include native neighboring opens for short windows without exceeding
        # the existing provider maximum window on long gaps.
        pad=delta if intraday and end-start+2*delta<=timedelta(days=WINDOW[frame]) else timedelta(0)
        rows,report=await request_window(symbol,frame,start-pad,end+pad)
        stamps={parse(r["bar_start"]) for r in rows}
        if intraday and any((stamp-start)%delta for stamp in stamps):raise FeedError("MisalignedRepairCandle")
        await asyncio.to_thread(store,symbol,frame,rows)
        recovered=sum(start<=stamp<=end for stamp in stamps)
        expected=int((end-start)/delta)+1 if intraday else None
        # Coarse calendar frames and unverified closures have no exact expected
        # trading bar count. The next audit observes remaining discontinuities.
        state="recovered" if expected is not None and recovered==expected else "unresolved"
        if not intraday and recovered:state="updated"
        return {**report,"state":state,"expected_intervals":expected,"recovered_intervals":recovered,
            "gap_start":iso(start),"gap_end":iso(end),"remaining_candidate_windows":len(gaps),
            "session_calendar_verified":False,"calendar_mode":mode,"asset_errors":{}}

def prioritize_recent(symbol,operation,frame):
    """Use the existing request slot for overdue learning candles, not extra quota."""
    if operation=="recent":return operation,frame
    db=get_supabase();t=now()
    # This is an age-based fetch priority, not proof that a market was open.
    if t.weekday()>=5:return operation,frame
    candidates=[]
    for f,hours in (("M5",4),("M15",4),("M30",8),("H1",8),("H4",12),("D1",96),("W1",240)):
        data=filt(db.table("broker_candles").select("bar_start"),symbol,f).order("bar_start",desc=True).limit(1).execute().data
        age=(t-parse(data[0]["bar_start"])).total_seconds()/3600 if data else 10000
        if age>hours:candidates.append((age/hours,f))
    if candidates:return "recent",max(candidates)[1]
    return operation,frame

async def scheduled():
    if not configured() or not get_settings().tickerall_history_enabled:return {"state":"disabled","asset_errors":{}}
    syms=symbols()
    if not syms:return {"state":"mapping_required","asset_errors":{}}
    slot=int(now().timestamp())//3600
    # Alternate whole slots if two instruments explicitly enabled. Preserve
    # the eight-slot plan per instrument, never double the candle-window budget.
    symbol=syms[slot%len(syms)];slot//=len(syms)
    try:
        wait=history_remaining()
        if 0<wait<=12:
            # Let short in-process history cooldowns expire instead of failing
            # the hourly refresh before its first broker candle request.
            await asyncio.sleep(wait)
        counts=await asyncio.to_thread(learning_counts,symbol)
        states={j["timeframe"]:j["status"] for j in await asyncio.to_thread(jobs) if j["symbol"]==symbol}
        operation,frame=scheduled_plan(slot,counts,states)
        # Preserve periodic historical repair/backfill even if a provider is stale.
        if slot%8 in (1,3,5):operation,frame=await asyncio.to_thread(prioritize_recent,symbol,operation,frame)
        # First successful recovery refreshes current M15 before resuming rotation.
        if RECOVERY.get("state") in ("retry_wait","operator_action_required","credential_or_opt_in_required","reconnecting"):
            operation,frame="recent","M15"
        tail_recovery=(slot%2==0 and RECOVERY.get("state") not in ("retry_wait","operator_action_required","credential_or_opt_in_required","reconnecting")
                       and await asyncio.to_thread(overdue_gold_tail,symbol,now()))
        if tail_recovery:
            operation,frame="recover_tail","M5"
            result=await recover_recent_tail(symbol,frame)
        elif operation=="recent":result=await recent(symbol,frame)
        elif operation=="repair":result=await repair_recent_gap(symbol,frame,slot//8)
        else:result=await backfill(symbol,frame)
        # Bootstrap missing native training frames in additional bounded windows.
        # Stop on a provider error and respect persisted backfill cursors/floors.
        bootstrap=[]
        if len(syms)==1 and not tail_recovery and not result.get("asset_errors"):
            missing=sorted((f for f in LEARNING_FRAMES if counts.get(f,0)<LEARNING_TARGETS[f] and states.get(f) not in ("floor","complete") and f!=frame),key=lambda f:counts.get(f,0)/LEARNING_TARGETS[f])
            for f in missing[:2]:
                extra=await backfill(symbol,f)
                bootstrap.append({"timeframe":f,**extra})
                if extra.get("asset_errors"):break
        maintenance=None
        # Keep the original maximum three windows per invocation. When
        # learning bootstrap is busy, do not increase the provider budget.
        if not result.get("asset_errors") and not any(x.get("asset_errors") for x in bootstrap) and len(bootstrap)<2:
            mop,mframe=maintenance_plan(slot)
            # Reserve alternating slots for the weakest specialist coverage.
            # Retain the ordinary all-frame rotation on the other slots.
            if tail_recovery:mop,mframe="repair","M5"
            elif slot%4==1:mop,mframe="repair","M5"
            elif slot%4==3:mop,mframe="recent","M30"
            if (mop,mframe)!=(operation,frame):
                try:
                    extra=await (recent(symbol,mframe) if mop=="recent" else repair_recent_gap(symbol,mframe,slot//18,newest=tail_recovery))
                    maintenance={"operation":mop,"timeframe":mframe,**extra}
                except FeedError as exc:
                    maintenance={"operation":mop,"timeframe":mframe,"state":"blocked","asset_errors":{"tickerall":str(exc)}}
        errors={**result.get("asset_errors",{})}
        for extra in bootstrap:errors.update(extra.get("asset_errors",{}))
        if maintenance:errors.update(maintenance.get("asset_errors",{}))
        return {**result,"operation":operation,"timeframe":frame,"learning_counts_before":counts,"bootstrap":bootstrap,"maintenance":maintenance,"recovery":recovery_status(),"asset_errors":errors}
    except FeedError as exc:
        if str(exc)=="BrokerMarketClosed":return {"state":"reviewed_closed","recovery":recovery_status(),"asset_errors":{}}
        reason=str(exc)
        # Preserve the actual root cause across cooldowns, rather than reporting
        # a generic retry failure that conceals the required operator action.
        if reason=="BrokerReconnectCooldown" and RECOVERY.get("last_error"):
            reason=RECOVERY["last_error"]
        return {"state":"blocked","recovery":recovery_status(),"asset_errors":{"tickerall":reason}}


# One bounded startup recovery task, only when no existing live collector
# already performs the same operation. No artificial keep-alive requests.
STARTUP_TASK=None
async def startup_recovery():
    try:
        await asyncio.wait_for(account(),timeout=60)
    except asyncio.CancelledError:raise
    except (FeedError,TimeoutError):
        # Existing diagnostics and scheduled refresh report the next attempt.
        pass

def start_recovery():
    global STARTUP_TASK
    s=get_settings()
    if (configured() and getattr(s,"tickerall_auto_reconnect_enabled",False)
        and getattr(s,"tickerall_demo_investor_password","")
        and getattr(s,"tickerall_history_enabled",False)
        and not getattr(s,"tickerall_stream_enabled",False)
        and not getattr(s,"tickerall_live_research_enabled",False)
        and (STARTUP_TASK is None or STARTUP_TASK.done())):
        STARTUP_TASK=asyncio.create_task(startup_recovery())

async def stop_recovery():
    global STARTUP_TASK
    if STARTUP_TASK is not None:
        STARTUP_TASK.cancel()
        await asyncio.gather(STARTUP_TASK,return_exceptions=True)
        STARTUP_TASK=None
