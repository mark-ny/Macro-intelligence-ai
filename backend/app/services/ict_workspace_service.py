"""Causal ICT workspace over completed OHLC bars. Heuristics, not order flow."""
from datetime import datetime,timezone,timedelta
from statistics import median
from math import isfinite
import httpx
import asyncio
from app.cache import ttl_cache,clear_cache
from app.database import get_supabase
from app.config import get_settings
from app.services.market_data_service import get_stored_bars,resample_bars,validate_daily_bars,TIME_SERIES_URL,daily_request_params,completed_daily_values,MarketFeedError
from app.services.ict_service import detect_swings
from app.services.advanced_ict_service import get_advanced,liquidity_levels
from app.services.ai_decision_service import get_latest_decision

PEERS={"XAUUSD":"SLV","NQ":"SPY"}
PEER_LABELS={"XAUUSD":"SLV (silver ETF proxy)","NQ":"SPY (S&P 500 ETF proxy)"}
VERSION="ict-workspace-v1"

def clean_bars(bars,now):
    result={}
    for b in bars:
        d=b["datetime"][:10]
        if d>=now.date().isoformat():continue
        p={k:float(b[k]) for k in ("open","high","low","close")}
        if all(isfinite(v) and v>0 for v in p.values()) and p["low"]<=min(p["open"],p["close"])<=max(p["open"],p["close"])<=p["high"]:
            result[d]={"datetime":d,**p}
    return [result[d] for d in sorted(result)]

def displacement(bars,i):
    if i<14:return None
    baseline=median(float(b["high"])-float(b["low"]) for b in bars[i-14:i])
    if baseline<=0:return None
    b=bars[i];body=abs(b["close"]-b["open"]);span=b["high"]-b["low"]
    return {"body_to_prior_range":round(body/baseline,3),"body_fraction":round(body/span,3) if span>0 else 0,
            "strong":bool(body>=1.5*baseline and span>0 and body/span>=.65)}

def structure_events(bars,window=3):
    swings=detect_swings(bars,window=window);confirmed=[];cursor=0;events=[];prior=0;broken=set()
    for i,b in enumerate(bars):
        while cursor<len(swings) and swings[cursor]["index"]+window<i:
            confirmed.append(swings[cursor]);cursor+=1
        if i<1:continue
        h=next((s for s in reversed(confirmed) if s["type"]=="swing_high"),None)
        l=next((s for s in reversed(confirmed) if s["type"]=="swing_low"),None)
        if not h or not l:continue
        side=1 if bars[i-1]["close"]<=h["price"]<b["close"] else -1 if bars[i-1]["close"]>=l["price"]>b["close"] else 0
        if not side:continue
        pivot=h if side==1 else l;key=(side,pivot["index"])
        if key in broken:continue
        broken.add(key);d=displacement(bars,i)
        kind="BOS" if prior==side else "MSS" if prior==-side and d and d["strong"] else "CHOCH" if prior==-side else "initial_break"
        events.append({"date":b["datetime"],"index":i,"kind":kind,"side":side,"level":pivot["price"],"invalidation":l["price"] if side==1 else h["price"],"displacement":d})
        prior=side
    return events

def zone_status(bars,start,low,high,side):
    status="unmitigated";first_touch=None;invalidated=None
    for b in bars[start+1:]:
        if side*(b["close"]-(low if side==1 else high))<0:
            invalidated=b["datetime"];status="invalidated";break
        if b["low"]<=high and b["high"]>=low:
            if first_touch is None:first_touch=b["datetime"]
            if (side==1 and b["low"]<=low) or (side==-1 and b["high"]>=high):status="filled"
            elif status!="filled":status="partially_mitigated"
    return {"status":status,"first_touch":first_touch,"invalidated_at":invalidated}

def gap_zones(bars):
    zones=[]
    for i in range(2,len(bars)):
        a,b=bars[i-2],bars[i]
        side=1 if b["low"]>a["high"] else -1 if b["high"]<a["low"] else 0
        if not side:continue
        low,high=(a["high"],b["low"]) if side==1 else (b["high"],a["low"])
        status=zone_status(bars,i,low,high,side)
        zones.append({"kind":"FVG","date":b["datetime"],"side":side,"low":low,"high":high,"mid":(low+high)/2,**status})
        if status["invalidated_at"]:
            inv=next(j for j,c in enumerate(bars) if c["datetime"]==status["invalidated_at"])
            zones.append({"kind":"inverse_FVG","date":bars[inv]["datetime"],"side":-side,"low":low,"high":high,"mid":(low+high)/2,**zone_status(bars,inv,low,high,-side)})
    return sorted(zones,key=lambda z:z["date"])[-24:]

def order_blocks(bars,events):
    result=[]
    for e in events:
        i=e["index"];side=e["side"];d=e["displacement"]
        if not d or not d["strong"]:continue
        opposite=next((b for b in reversed(bars[max(0,i-6):i]) if side*(b["close"]-b["open"])<0),None)
        if not opposite:continue
        low,high=opposite["low"],opposite["high"]
        status=zone_status(bars,i,low,high,side)
        result.append({"kind":"order_block_candidate","date":e["date"],"origin":opposite["datetime"],"side":side,"low":low,"high":high,"mid":(low+high)/2,
                       "quality_score":min(100,round(40+20*d["body_to_prior_range"])) if status["status"]!="invalidated" else 0,**status})
    return result[-12:]

def range_map(bars):
    out=[]
    for name,n in (("20-session",20),("60-session",60)):
        if len(bars)<n:continue
        selected=bars[-n:];high=max(b["high"] for b in selected);low=min(b["low"] for b in selected);mid=(high+low)/2
        out.append({"name":name,"low":low,"high":high,"equilibrium":mid,"location":"premium" if bars[-1]["close"]>mid else "discount" if bars[-1]["close"]<mid else "equilibrium",
                    "start":selected[0]["datetime"],"end":selected[-1]["datetime"]})
    return out

def rank_liquidity(bars,ranges):
    levels=liquidity_levels(bars)
    dealing=ranges[0] if ranges else None
    for x in levels:
        x["classification"]="external" if dealing and (x["level"]>=dealing["high"] or x["level"]<=dealing["low"]) else "internal"
        x["rank_score"]=round((2 if x["classification"]=="external" else 1)/(1+x["distance_pct"]),4)
    return sorted(levels,key=lambda x:-x["rank_score"])

def opening_levels(bars):
    if not bars:return {"opens":[],"gaps":[]}
    opens=[]
    for period,name in (("1W","week"),("1M","month"),("1Q","quarter")):
        grouped=resample_bars(bars,period)
        current=grouped[-1]
        opens.append({"period":name,"open":current["open"],"as_of":current["datetime"],"return_pct":round((current["close"]/current["open"]-1)*100,3)})
    gaps=[]
    for a,b in zip(bars[:-1],bars[1:]):
        if a["close"]==b["open"]:continue
        first=datetime.fromisoformat(a["datetime"]);second=datetime.fromisoformat(b["datetime"])
        weekly=first.isocalendar()[:2]!=second.isocalendar()[:2]
        low,high=sorted((a["close"],b["open"]))
        gaps.append({"date":b["datetime"],"kind":"weekly_provider_bar_gap" if weekly else "daily_provider_bar_gap","low":low,"high":high,"mid":(low+high)/2})
    return {"opens":opens,"gaps":gaps[-12:],"methodology":"Provider daily close/open gaps, not verified futures NDOG/NWOG session boundaries. Quarterly open is observed price, not a fixed quarterly prediction."}

def smt_pair(primary,peer):
    """Matched daily extremes over preceding 20 common sessions.
    A fresh one-sided break is a divergence candidate, never a trade vote.
    """
    a={b["datetime"]:b for b in primary};b={v["datetime"]:v for v in peer};dates=sorted(set(a)&set(b))
    if len(dates)<21:return {"state":"insufficient_data","events":[],"as_of":dates[-1] if dates else None}
    events=[]
    for i in range(max(20,len(dates)-30),len(dates)):
        d=dates[i];past=dates[i-20:i]
        ah=a[d]["high"]>max(a[x]["high"] for x in past);bh=b[d]["high"]>max(b[x]["high"] for x in past)
        al=a[d]["low"]<min(a[x]["low"] for x in past);bl=b[d]["low"]<min(b[x]["low"] for x in past)
        if ah!=bh and al!=bl:continue
        if ah!=bh:events.append({"date":d,"direction":"bearish_candidate","breaking_instrument":"primary" if ah else "peer","kind":"one_sided_20_session_high"})
        elif al!=bl:events.append({"date":d,"direction":"bullish_candidate","breaking_instrument":"primary" if al else "peer","kind":"one_sided_20_session_low"})
    return {"state":"available","events":events[-8:],"as_of":dates[-1],"methodology":"Matched daily high/low breakout divergence; ETF and spot sessions can differ. Research context only, not synchronized intraday futures SMT."}

def provider_error(exc):
    # Keep only the HTTP code, never the request URL containing the API key.
    if isinstance(exc,MarketFeedError):
        return exc.code
    if isinstance(exc,httpx.HTTPStatusError):
        return "HTTPStatus"+str(exc.response.status_code)
    return type(exc).__name__

async def fetch_peer_bars(symbol,now,outputsize=180):
    """Retry one transient GET failure on a fresh connection; never retry quota or auth errors."""
    params=daily_request_params(symbol,outputsize,get_settings().twelvedata_api_key,now)
    for attempt in range(2):
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                response=await client.get(TIME_SERIES_URL,params=params)
                response.raise_for_status()
                payload=response.json()
            break
        except (httpx.TransportError,httpx.HTTPStatusError) as exc:
            if attempt or (isinstance(exc,httpx.HTTPStatusError) and not 500<=exc.response.status_code<600):
                raise
            await asyncio.sleep(1)
    if not isinstance(payload,dict):
        raise MarketFeedError("InvalidProviderPayload")
    if payload.get("status")=="error":
        raise MarketFeedError("ProviderRateLimited" if payload.get("code") in (429,"429") else "ProviderRejectedRequest")
    bars=completed_daily_values(payload.get("values"),now)
    validate_daily_bars(bars,now)
    if len(bars)<21:raise MarketFeedError("InsufficientCompletedPeerHistory")
    return bars

async def refresh_peers():
    db=get_supabase();now=datetime.now(timezone.utc);today=now.date().isoformat();errors={};written=0
    for asset,symbol in PEERS.items():
        try:
            existing=db.table("ict_peer_prices").select("fetched_on").eq("asset",asset).eq("symbol",symbol).eq("fetched_on",today).limit(1).execute().data
            if existing:continue
            count=db.table("ict_peer_prices").select("date",count="exact").eq("asset",asset).eq("symbol",symbol).limit(1).execute().count or 0
            # One wider historical request per day, not repeated hourly.
            bars=await fetch_peer_bars(symbol,now,1500 if count<800 else 180)
            rows=[{"asset":asset,"symbol":symbol,"date":b["datetime"],"fetched_on":today,**{k:b[k] for k in ("open","high","low","close")}} for b in bars]
            for i in range(0,len(rows),250):
                db.table("ict_peer_prices").upsert(rows[i:i+250],on_conflict="asset,date").execute();written+=len(rows[i:i+250])
        except Exception as exc:errors[asset]=provider_error(exc)
    clear_cache();return {"rows_written":written,"peer_errors":errors}

def setup_grade(primary,events,zones,targets,smt):
    side={"long":1,"short":-1}.get(primary.get("decision"),0)
    detail=primary.get("contributing_factors") or {};structure=detail.get("structure")
    checks={"confirmed_primary":bool(side and structure),"liquidity_target":bool(side and any(x["side"]==("buy_side" if side==1 else "sell_side") for x in targets)),
            "displacement":bool(side and events and events[-1]["side"]==side and (events[-1]["displacement"] or {}).get("strong")),
            "unmitigated_array":bool(side and any(z["side"]==side and z["status"] in ("unmitigated","partially_mitigated") for z in zones)),
            "timeframe_alignment":bool(side and (detail.get("price_factors") or {}).get("timeframes")==side)}
    weights={"confirmed_primary":30,"liquidity_target":25,"displacement":20,"unmitigated_array":15,"timeframe_alignment":10}
    score=sum(weights[k] for k,v in checks.items() if v)
    eligible=checks["confirmed_primary"] and checks["liquidity_target"] and score>=65
    return {"score":score,"grade":"A" if eligible and score>=85 else "B" if eligible else "unconfirmed","eligible":eligible,
            "direction":primary.get("decision") if eligible else "neutral","checks":checks,"invalidation":structure["invalidation"] if structure else None}

@ttl_cache(seconds=120)
async def get_workspace(asset):
    now=datetime.now(timezone.utc);bars=clean_bars(await get_stored_bars(asset,days_back=800),now)
    daily=bars[-180:];events=structure_events(daily);zones=gap_zones(daily)+order_blocks(daily,events);ranges=range_map(daily);targets=rank_liquidity(daily,ranges)
    primary=await get_latest_decision(asset) or {}
    if not daily or (now.date()-datetime.fromisoformat(daily[-1]["datetime"]).date()).days>7 or (primary.get("contributing_factors") or {}).get("observation_date")!=(daily[-1]["datetime"] if daily else None):primary={}
    try:peer=get_supabase().table("ict_peer_prices").select("date,open,high,low,close").eq("asset",asset).eq("symbol",PEERS[asset]).order("date",desc=True).limit(180).execute().data
    except Exception:peer=[]
    smt=smt_pair(daily,clean_bars([{"datetime":p["date"],**p} for p in peer],now))
    if smt["as_of"] and (now.date()-datetime.fromisoformat(smt["as_of"]).date()).days>7:smt["state"]="stale"
    smt["peer"]=PEER_LABELS[asset]
    try:advanced=await get_advanced(asset)
    except Exception:advanced={"sessions":[],"power_of_three":[]}
    return {"asset":asset,"version":VERSION,"as_of":daily[-1]["datetime"] if daily else None,"primary_bias":primary.get("decision","neutral"),
            "bars":daily[-90:],"structure":events[-15:],"zones":sorted(zones,key=lambda z:z["date"])[-30:],"ranges":ranges,"targets":targets,
            "opening":opening_levels(bars),"smt":smt,"setup":setup_grade(primary,events,zones,targets,smt),"sessions":advanced["sessions"],"power_of_three":advanced["power_of_three"],
            "methodology":"Completed daily candles, confirmed pivots, heuristic liquidity/arrays and conservative setup grade. QQQ/SPY and spot gold/SLV silver ETF are proxies, not actual futures SMT. No news-direction input."}
