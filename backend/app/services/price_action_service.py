"""Price-first policy. News and macro reports never determine direction.

A pivot is available only after its right-hand confirmation candles.
Only a fresh close crossing a previously confirmed swing can authorize
direction. Liquidity levels are price-derived hypotheses, not order-book
data. Intermarket comparisons use available proxies, not actual SMT futures.
"""
from datetime import datetime,timezone,timedelta
from math import isfinite
from app.database import get_supabase
from app.services.market_data_service import get_stored_bars,resample_bars
from app.services.ict_service import detect_swings
from app.services.advanced_ict_service import liquidity_levels
from app.services.adaptive_model_service import get_model
from app.services.rl_research_service import get_model as get_rl
from app.services.macro_indicators_service import get_indicators
from app.services.news_service import get_upcoming_calendar

VERSION="price-action-first-v1"
WEIGHTS={"structure":30,"liquidity":20,"timeframes":15,"intermarket":15,"learning":10}
CONTEXT_WEIGHTS={"macro":8,"event_risk":2}
SIDES={-1:"short",0:"neutral",1:"long"}
DIRECTIONS={"long":1,"short":-1,"neutral":0}
WINDOW=3

def confirmed_structure(bars,window=WINDOW,max_age=15):
    if len(bars)<2*window+3:return None
    swings=detect_swings(bars,window=window)
    highs=[];lows=[];events=[];cursor=0
    # detect_swings lists chronological pivots; delay their availability.
    for i,b in enumerate(bars):
        while cursor<len(swings) and swings[cursor]["index"]+window<i:
            s=swings[cursor];(highs if s["type"]=="swing_high" else lows).append(s);cursor+=1
        if i==0 or not highs or not lows:continue
        h,l=float(highs[-1]["price"]),float(lows[-1]["price"])
        prev,c=float(bars[i-1]["close"]),float(b["close"])
        side=1 if prev<=h<c else -1 if prev>=l>c else 0
        if side:
            events.append({"side":side,"index":i,"confirmed_at":b["datetime"],"broken_level":h if side==1 else l,
                           "invalidation":l if side==1 else h})
    if not events:return None
    event=events[-1];later=bars[event["index"]+1:]
    if len(bars)-1-event["index"]>max_age:return None
    # A subsequent close through the protective swing invalidates the setup.
    if any(event["side"]*(float(b["close"])-event["invalidation"])<=0 for b in later):return None
    if event["side"]*(float(bars[-1]["close"])-event["invalidation"])<=0:return None
    return event

def liquidity_context(bars,structure):
    if not bars:return {"side":None,"targets":[],"sweep":None}
    pivots=detect_swings(bars,window=WINDOW)
    last=None
    for i in range(max(1,len(bars)-12),len(bars)):
        b=bars[i];confirmed=[s for s in pivots if s["index"]+WINDOW<i]
        high=next((s for s in reversed(confirmed) if s["type"]=="swing_high"),None)
        low=next((s for s in reversed(confirmed) if s["type"]=="swing_low"),None)
        up=high is not None and float(b["high"])>float(high["price"])>float(b["close"])
        down=low is not None and float(b["low"])<float(low["price"])<float(b["close"])
        if up!=down:last={"side":1 if down else -1,"date":b["datetime"],"level":float(low["price"] if down else high["price"])}
    levels=liquidity_levels(bars)
    targets=[x for x in levels if structure and x["side"]==("buy_side" if structure["side"]==1 else "sell_side")]
    # A target alone is not directional evidence. A sweep after the
    # current structure break in the opposite direction is a conflict.
    return {"side":last["side"] if last else 0 if levels else None,"targets":targets[:3],"sweep":last}

def intraday_structure(rows,now):
    clean=[]
    for row in sorted(rows,key=lambda r:r["bar_start"]):
        stamp=datetime.fromisoformat(row["bar_start"].replace("Z","+00:00"))
        if stamp+timedelta(minutes=15)>now:continue
        if clean and stamp-datetime.fromisoformat(clean[-1]["datetime"].replace("Z","+00:00"))!=timedelta(minutes=15):
            clean=[]
        candle={"datetime":row["bar_start"],**{k:float(row[k]) for k in ("open","high","low","close")}}
        if not all(isfinite(candle[k]) and candle[k]>0 for k in ("open","high","low","close")):clean=[];continue
        clean.append(candle)
    if len(clean)<16 or now-datetime.fromisoformat(clean[-1]["datetime"].replace("Z","+00:00"))>timedelta(hours=4):return None
    event=confirmed_structure(clean,window=2,max_age=12)
    return event["side"] if event else 0

def timeframe_context(bars):
    result={}
    for name,period in (("weekly","1W"),("monthly","1M")):
        data=resample_bars(bars,period)[:-1]
        event=confirmed_structure(data[-100:],window=2,max_age=12)
        result[name]=event["side"] if event else 0 if len(data)>=12 else None
    available=[v for v in result.values() if v is not None]
    value=(1 if sum(available)>0 else -1 if sum(available)<0 else 0) if available else None
    return value,result

def aligned_intermarket(asset,bars,other):
    a={b["datetime"][:10]:float(b["close"]) for b in bars}
    b={str(r["date"])[:10]:float(r["value"]) for r in other}
    dates=sorted(set(a)&set(b))[-21:]
    if len(dates)<21 or any(not isfinite(v) or v<=0 for d in dates for v in (a[d],b[d])):return None,{}
    start,end=dates[0],dates[-1]
    own=a[end]/a[start]-1;peer=b[end]/b[start]-1
    expected=-peer if asset=="XAUUSD" else peer
    side=1 if expected>.003 else -1 if expected<-.003 else 0
    return side,{"as_of":end,"observations":len(dates),"asset_return_pct":round(own*100,3),"peer_return_pct":round(peer*100,3),
                 "peer":"broad USD index (inverse heuristic)" if asset=="XAUUSD" else "S&P 500 cash index",
                 "divergent":own*expected<0,"methodology":"Matched close returns; not futures SMT or causal proof."}

def policy(factors,structure,targets,fresh):
    valid={k:v for k,v in factors.items() if k in WEIGHTS and v in (-1,0,1)}
    score=sum(WEIGHTS[k]*v for k,v in valid.items())/100
    coverage=sum(WEIGHTS[k] for k in valid)/90
    side=structure["side"] if structure else 0
    # Missing macro/news cannot block a price setup. Missing price inputs,
    # contradictory higher-timeframe structure or inadequate score can.
    if not fresh:reason="stale_price"
    elif not side:reason="unconfirmed_structure"
    elif not targets:reason="no_mapped_liquidity_target"
    elif factors.get("timeframes")==-side:reason="higher_timeframe_conflict"
    elif coverage<.65:reason="insufficient_price_coverage"
    elif score*side<.35:reason="insufficient_price_alignment"
    else:reason="confirmed_price_alignment"
    decision=SIDES[side] if reason=="confirmed_price_alignment" else "neutral"
    return {"decision":decision,"score":round(score,4),"coverage":round(coverage,4),"guard":reason,
            "price_weight":90,"macro_context_weight":8,"event_risk_weight":2}

async def build_price_decision(asset):
    now=datetime.now(timezone.utc);today=now.date().isoformat();db=get_supabase()
    bars=sorted((b for b in await get_stored_bars(asset) if b["datetime"][:10]<today),key=lambda b:b["datetime"])
    fresh=bool(bars and (now.date()-datetime.fromisoformat(bars[-1]["datetime"][:10]).date()).days<=7)
    obs=bars[-1]["datetime"][:10] if bars else None
    structure=confirmed_structure(bars[-180:]) if fresh else None
    liq=liquidity_context(bars[-180:],structure) if fresh else {"side":None,"targets":[],"sweep":None}
    tf,tf_detail=timeframe_context(bars) if fresh else (None,{})
    try:
        rows=db.table("intraday_prices").select("bar_start,open,high,low,close").eq("asset",asset).order("bar_start",desc=True).limit(96).execute().data
        tf_detail["intraday_15m"]=intraday_structure(rows,now)
    except Exception:tf_detail["intraday_15m"]=None
    # Lower-timeframe evidence can confirm or weaken, but cannot override a
    # higher-timeframe conflict. Missing intraday is explicitly unavailable.
    intra=tf_detail["intraday_15m"]
    if tf is not None and intra is not None:
        if tf==0 and intra!=0:tf=0  # no lower-timeframe promotion of neutral HTF
        elif tf!=0 and intra==-tf:tf=0
    if structure and any(tf_detail.get(k)==-structure["side"] for k in ("weekly","monthly")):tf=-structure["side"]
    inter=None;inter_detail={};dollar_trend=None
    try:
        code="DTWEXBGS" if asset=="XAUUSD" else "SP500"
        peer=db.table("macro_observations").select("date,value").eq("series",code).lt("date",today).order("date",desc=True).limit(80).execute().data
        inter,inter_detail=aligned_intermarket(asset,bars,peer)
        if not inter_detail or (now.date()-datetime.fromisoformat(inter_detail["as_of"]).date()).days>10:inter=None
        dollar=db.table("dxy_data").select("date,value").lt("date",today).order("date",desc=True).limit(21).execute().data
        if len(dollar)==21 and float(dollar[-1]["value"])>0 and (now.date()-datetime.fromisoformat(dollar[0]["date"]).date()).days<=10:
            change=float(dollar[0]["value"])/float(dollar[-1]["value"])-1
            dollar_trend="up" if change>.003 else "down" if change<-.003 else "flat"
    except Exception:inter=None;inter_detail={}
    learning=None;model_details={}
    try:
        models=[await get_model(asset),await get_rl(asset)]
        votes=[DIRECTIONS[m["forecast"]] for m in models if m and m["observation_date"]==obs and m["forecast"] in DIRECTIONS and m["metrics"].get("mean_net_return_pct") is not None and m["metrics"].get("baseline_mean_net_return_pct") is not None and m["metrics"]["mean_net_return_pct"]>0 and m["metrics"]["mean_net_return_pct"]>m["metrics"]["baseline_mean_net_return_pct"]]
        if votes:learning=1 if sum(votes)>0 else -1 if sum(votes)<0 else 0
        model_details={"eligible_price_models":len(votes),"status":"historical_screen_only"}
    except Exception:pass
    macro={}
    try:
        for row in (await get_indicators())["indicators"]:
            if row["series"] in {"DFII10","VIXCLS","BAMLH0A0HYM2","PCEPILFE","UNRATE"}:
                macro[row["series"]]={k:row.get(k) for k in ("value","change","state","as_of")}
    except Exception:pass
    events={"state":"unknown","count":None}
    try:
        upcoming=await get_upcoming_calendar(days_ahead=1)
        if isinstance(upcoming,list):events={"state":"available","count":len(upcoming)}
    except Exception:pass
    factors={"structure":structure["side"] if structure else 0 if fresh else None,"liquidity":liq["side"],"timeframes":tf,"intermarket":inter,"learning":learning}
    result=policy(factors,structure,liq["targets"],fresh)
    return {"asset":asset,"decision":result["decision"],"confidence":abs(result["score"]) if result["decision"]!="neutral" else 0,
            "rationale":"Price-action-first: "+result["guard"].replace("_"," ")+". News and macro releases are context only. "+("Confirmed swing break "+str(structure["confirmed_at"])+"; invalidation "+str(structure["invalidation"])+"." if structure else "No valid confirmed swing break."),
            "contributing_factors":{"model_version":VERSION,"observation_date":obs,"price_factors":factors,"weights":WEIGHTS,"policy":result,"structure":structure,
                "liquidity":liq,"timeframes":tf_detail,"intermarket":inter_detail,"learning":model_details,"macro_context":macro,"event_risk":events,
                "dxy_trend":dollar_trend,"ict_signal":"bullish" if factors["structure"]==1 else "bearish" if factors["structure"]==-1 else None}}
