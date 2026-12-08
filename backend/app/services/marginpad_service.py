"""Read-only MarginPad index adapter; never substitutes CME, QQQ or MT5 data."""
import asyncio,json,time
from collections import deque
from datetime import datetime,timezone,timedelta
from hashlib import sha256
from math import isfinite
import httpx
from app.config import get_settings
from app.database import get_supabase
from app.services import tickerall_service as native

BASE="https://marginpad.io"
FRAMES={"M1":1,"M5":5,"M15":15,"M30":30,"H1":60,"H4":240,"D1":1440}
LEARNING=("M15","H1","H4")
SYMBOLS=("NAS100",)  # documented Nasdaq 100 index simulator; never auto-map aliases
LOCK=asyncio.Lock()
RATE_LOCK=asyncio.Lock()
HITS=deque()
COOLDOWN={"until":0.,"diagnostic":None}
def retry_remaining():
    from math import ceil
    return max(0,ceil(COOLDOWN["until"]-time.monotonic()))
class MarginError(Exception):pass
def now():return datetime.now(timezone.utc)
def symbol():
    s=get_settings().marginpad_nasdaq_symbol.strip()
    return s if s in SYMBOLS else ""
def enabled():return get_settings().marginpad_enabled and bool(symbol())
def dataset():return sha256(("marginpad:index:v1:"+symbol()).encode()).hexdigest()
def scoped(table,fields="*"):
    return get_supabase().table(table).select(fields).eq("dataset",dataset()).eq("symbol",symbol())
async def get(path,params=None):
    if path not in {"/api/bot/v1/markets","/api/bot/v1/price","/api/bot/v1/klines","/api/v1/funding","/api/v1/open-interest","/api/v1/long-short","/api/v1/liquidations","/api/v1/clusters"}:raise MarginError("UnsupportedEndpoint")
    for attempt in range(2):
        async with RATE_LOCK:
            t=time.monotonic()
            if retry_remaining():raise MarginError("ProviderRateCooldown")
            while HITS and t-HITS[0]>=60:HITS.popleft()
            if len(HITS)>=max(1,min(30,get_settings().marginpad_requests_per_minute)):raise MarginError("LocalRateLimit")
            HITS.append(t)
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(20,connect=5),follow_redirects=False) as client:
                async with client.stream("GET",BASE+path,params=params,headers={"Accept":"application/json",**({"X-API-Key":get_settings().marginpad_api_key} if path=="/api/bot/v1/markets" and get_settings().marginpad_api_key else {})}) as r:
                    if r.status_code==429:
                        wait=native.retry_after(r)
                        COOLDOWN.update(until=max(COOLDOWN["until"],time.monotonic()+wait),diagnostic="HTTPStatus429")
                        raise MarginError("HTTPStatus429")
                    if r.status_code>=500 and attempt==0:
                        await asyncio.sleep(1);continue
                    if r.status_code!=200:
                        # Never log provider error bodies (they may contain private details).
                        code="HTTPStatus"+str(r.status_code)
                        if r.status_code==409 and path.endswith("/price"):
                            code="QuoteConflict409"
                            body=bytearray()
                            async for chunk in r.aiter_bytes():
                                if len(body)+len(chunk)>4096:break
                                body.extend(chunk)
                            try:
                                payload=json.loads(body)
                                if isinstance(payload,dict) and payload.get("error")=="market_closed" and payload.get("symbol")==symbol():code="MarketClosed"
                            except (ValueError,UnicodeDecodeError):pass
                        raise MarginError(code)
                    body=bytearray()
                    async for chunk in r.aiter_bytes():
                        if len(body)+len(chunk)>2000000:raise MarginError("ResponseTooLarge")
                        body.extend(chunk)
                    return json.loads(body)
        except httpx.TransportError:
            if attempt:raise MarginError("TransportError") from None
            await asyncio.sleep(1)
        except (ValueError,UnicodeDecodeError):raise MarginError("InvalidJSON") from None
    raise MarginError("ProviderUnavailable")

def number(v):
    if isinstance(v,bool):raise MarginError("InvalidNumber")
    try:x=float(v)
    except (TypeError,ValueError):raise MarginError("InvalidNumber") from None
    if not isfinite(x):raise MarginError("InvalidNumber")
    return x

def normalize(payload,frame,as_of,end=None):
    # Live contract probe observed Unix seconds and OHLC object arrays.
    if isinstance(payload,dict) and payload.get("ok") is True:payload=payload.get("data")
    if not isinstance(payload,list) or len(payload)>2000:raise MarginError("InvalidCandleShape")
    found={};delta=timedelta(minutes=FRAMES[frame])
    for r in payload:
        t=number(r["time"])
        if int(t)!=t or not 946684800<=t<=as_of.timestamp():raise MarginError("InvalidTimestamp")
        stamp=datetime.fromtimestamp(t,timezone.utc)
        if end is not None and stamp>end:raise MarginError("PaginationNotHonored")
        if stamp+delta>as_of:continue
        b={k:number(r[k]) for k in ("open","high","low","close")}
        if min(b.values())<=0 or not b["low"]<=min(b["open"],b["close"])<=max(b["open"],b["close"])<=b["high"]:raise MarginError("InvalidOHLC")
        # Provider volume units differ from MT5 tick count; do not coerce.
        row={"bar_start":stamp.isoformat(),**b,"spread":None,"tick_volume":None}
        if stamp in found and row!=found[stamp]:raise MarginError("ConflictingCandles")
        found[stamp]=row
    return [found[k] for k in sorted(found)]

async def discover():
    p=await get("/api/bot/v1/markets")
    if isinstance(p,dict):p=p.get("markets",p.get("data"))
    if not isinstance(p,list):raise MarginError("InvalidMarketCatalog")
    return [{"symbol":x["symbol"],"asset_class":x.get("asset_class")} for x in p if isinstance(x,dict) and x.get("symbol") in SYMBOLS and x.get("asset_class")=="index"]

async def verify():
    if not enabled():raise MarginError("ConfigurationRequired")
    # Public historical candles do not require account authentication.
    # Verify the optional catalogue separately; failures must not stall public
    # history. No executable quotes or signal promotion from this mapping.
    return True

def rows(frame,limit=600,after=None,ascending=False):
    if not enabled():return []
    out=[]
    for offset in range(0,limit,500):
        q=scoped("broker_candles","bar_start,open,high,low,close,spread").eq("timeframe",frame)
        if after:q=q.gt("bar_start",after)
        batch=q.order("bar_start",desc=not ascending).range(offset,min(offset+499,limit-1)).execute().data
        out.extend(batch)
        if len(batch)<500:break
    return sorted([{"datetime":r["bar_start"],**{k:r[k] for k in ("open","high","low","close","spread")}} for r in out if native.parse(r["bar_start"])+timedelta(minutes=FRAMES[frame])<=now()],key=lambda x:native.parse(x["datetime"]))

def store(frame,bars):
    for i in range(0,len(bars),250):
        get_supabase().table("broker_candles").upsert([{"dataset":dataset(),"symbol":symbol(),"timeframe":frame,**b} for b in bars[i:i+250]],on_conflict="dataset,symbol,timeframe,bar_start",ignore_duplicates=True).execute()

async def collect(frame,mode="recent"):
    if frame not in FRAMES:raise MarginError("InvalidFrame")
    async with LOCK:
        await verify()
        params={"symbol":symbol(),"interval":FRAMES[frame]}
        end=None
        if mode=="backfill":
            def boundary():
                j=scoped("broker_history_jobs","status,cursor_at").eq("timeframe",frame).limit(1).execute().data
                return j[0] if j else None
            job=await asyncio.to_thread(boundary)
            if job and job["status"]=="floor":return {"state":"observed_history_floor","count":0}
            old=await asyncio.to_thread(rows,frame,1,None,True)
            if old:end=native.parse(old[0]["datetime"])-timedelta(milliseconds=1)
        elif mode=="repair":
            old=await asyncio.to_thread(rows,frame,600)
            from app.services import broker_session_calendar as calendar
            try:intervals=calendar.windows(symbol(),now(),"marginpad")
            except native.FeedError as exc:raise MarginError(str(exc)) from None
            gaps=(calendar.repair_gaps(old,FRAMES[frame]*60,now(),intervals) if intervals is not None else native.gap_candidates(old,frame,now())) if frame in LEARNING else []
            if not gaps:return {"state":"no_short_gap","count":0,"calendar_mode":"operator_reviewed" if intervals is not None else "heuristic"}
            a,b=gaps[(int(now().timestamp())//(8*3600))%len(gaps)];end=b
        if end:params["end"]=int(end.timestamp()*1000)
        bars=normalize(await get("/api/bot/v1/klines",params),frame,now(),end)
        if not bars:
            if mode=="backfill" and end:
                t=now();await asyncio.to_thread(lambda:get_supabase().table("broker_history_jobs").upsert({"dataset":dataset(),"symbol":symbol(),"timeframe":frame,"target_start":(t-timedelta(days=730)).isoformat(),"anchor_at":t.isoformat(),"cursor_at":end.isoformat(),"status":"floor","last_result":{"reason":"empty_page_not_proof_of_entire_archive"}},on_conflict="dataset,symbol,timeframe").execute())
            return {"state":"empty_or_floor","count":0}
        if mode=="repair":
            delta=timedelta(minutes=FRAMES[frame])
            bars=[r for r in bars if a<=native.parse(r["bar_start"])<=b and (native.parse(r["bar_start"])-a)%delta==timedelta(0)]
        elif mode=="recent":
            latest=await asyncio.to_thread(rows,frame,1)
            if latest:
                cutoff=native.parse(latest[-1]["datetime"])-timedelta(minutes=96*FRAMES[frame])
                bars=[r for r in bars if native.parse(r["bar_start"])>=cutoff]
        await asyncio.to_thread(store,frame,bars)
        return {"state":"stored" if bars else "unresolved","count":len(bars),"mode":mode,"frame":frame,"calendar_verified":False,"calendar_mode":"operator_reviewed" if mode=="repair" and intervals is not None else "heuristic" if mode=="repair" else "not_used"}

async def quote():
    if not enabled():return {"state":"disabled","price":None}
    try:
        p=await get("/api/bot/v1/price",{"symbol":symbol()})
        if p.get("symbol")!=symbol():raise MarginError("QuoteIdentityMismatch")
        price=number(p["price"]);stamp=datetime.fromtimestamp(number(p["ts"])/1000,timezone.utc)
        if price<=0 or stamp>now()+timedelta(seconds=30):raise MarginError("InvalidQuote")
        return {"state":"recent" if now()-stamp<=timedelta(seconds=120) else "aged","price":price,"as_of":stamp.isoformat(),"executable":False}
    except MarginError as exc:
        return {"state":"market_closed" if str(exc)=="MarketClosed" else "unavailable","price":None,"diagnostic":str(exc),"executable":False}
    except Exception as exc:return {"state":"unavailable","price":None,"diagnostic":type(exc).__name__,"executable":False}

def status():
    if not enabled():return {"state":"disabled_or_mapping_required","symbol":symbol() or None,"counts":{}}
    from app.services import broker_session_calendar as calendar,provider_continuity as continuity
    coverage={};reference=None
    for f in LEARNING:
        b=rows(f,2400 if f=="M15" else 600)
        if f=="M15":reference=continuity.historical_reference(b,900,now())
        coverage[f]={"loaded":len(b),"latest":b[-1]["datetime"] if b else None,"age_seconds":max(0,(now()-native.parse(b[-1]["datetime"])-timedelta(minutes=FRAMES[f])).total_seconds()) if b else None}
    return {"state":"stored_research","symbol":symbol(),"counts":coverage,"session_calendar":calendar.status(symbol(),now(),"marginpad"),"continuity":continuity.report("marginpad",symbol(),reference),"retry_after_seconds":retry_remaining(),"instrument":"MarginPad Nasdaq index reference, not CME NQ","provider":"marginpad","execution":False,"identity":"documented NAS100; exact response identity not independently verified"}

def missing_learning_frames():
    thresholds={"M15":1200,"H1":24,"H4":12}
    return [f for f,n in thresholds.items() if len(rows(f,n))<n]

async def connection_check():
    """Safe capability check; never return keys, account data or raw errors."""
    s=get_settings()
    result={"enabled":enabled(),"symbol":symbol() or None,
        "api_key_configured":bool(s.marginpad_api_key),"history_enabled":s.marginpad_history_enabled,
        "derivatives_enabled":s.marginpad_derivatives_enabled,
        "requests_per_minute":max(1,min(30,s.marginpad_requests_per_minute)),
        "retry_after_seconds":retry_remaining(),"rate_diagnostic":COOLDOWN["diagnostic"] if retry_remaining() else None,
        "tickerall_nasdaq_enabled":s.tickerall_nasdaq_research_enabled,
        "legacy_qqq_alerts_enabled":s.nasdaq_validated_alerts_enabled,
        "catalogue":"not_configured","quote":{"state":"disabled","price":None}}
    if not enabled():return result
    if s.marginpad_api_key:
        try:
            markets=await discover()
            result["catalogue"]="authenticated_index_verified" if symbol() in {x["symbol"] for x in markets} else "authenticated_mapping_unverified"
        except Exception as exc:
            result["catalogue"]=str(exc) if isinstance(exc,MarginError) else type(exc).__name__
    result["quote"]=await quote()
    if result["quote"]["state"] in ("unavailable","market_closed"):
        b=await asyncio.to_thread(rows,"M15",1)
        if b:
            # Historical reference is explicitly NOT a replacement live quote.
            result["last_completed_reference"]={"close":b[-1]["close"],"bar_start":b[-1]["datetime"],"live":False}
    return result

async def scheduled():
    if not enabled() or not get_settings().marginpad_history_enabled:return {"state":"disabled","asset_errors":{}}
    slot=int(now().timestamp())//3600
    results={};errors={}
    missing=await asyncio.to_thread(missing_learning_frames)
    # Refresh M15 every hour; alternate higher frames. Backfill only in
    # designated slots so historical pages cannot crowd out live observations.
    plan=[("M15","recent"),("H1" if slot%2==0 else "H4","recent")]
    # Bootstrap all required learning frames on first run, within 3 requests.
    for frame in missing:
        if (frame,"recent") not in plan:plan.append((frame,"recent"))
    if not missing and slot%8==3:plan.append((LEARNING[(slot//8)%3],"backfill"))
    elif not missing and slot%8==7:plan.append((LEARNING[(slot//8)%3],"repair"))
    for frame,mode in plan:
        try:results[frame+"_"+mode]=await collect(frame,mode)
        except Exception as exc:errors[frame+"_"+mode]=str(exc) if isinstance(exc,MarginError) else type(exc).__name__
    return {"state":"partial" if errors else "updated","results":results,"asset_errors":errors}
