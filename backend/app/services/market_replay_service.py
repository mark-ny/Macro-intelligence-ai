"""Price-only historical replay. Each thesis sees only its observed prefix.
Current provider historical candles may have revisions or adjustments;
this is a replay of stored data, not an as-published vintage database.
"""
from datetime import datetime,timezone
from math import isfinite
from app.cache import ttl_cache
from app.services.market_data_service import get_stored_bars,resample_bars
from app.services.ict_workspace_service import clean_bars,structure_events,rank_liquidity,range_map,gap_zones
from app.services.price_action_service import confirmed_structure,liquidity_context,timeframe_context,policy
from app.services.strategy_lab_service import fill,STARTING_CASH,HORIZON,STRATEGIES
VERSION="historical-price-replay-v1"
WARMUP=180
MAX_STEPS=90

def thesis(bars,*,confirmed=None):
    """All inputs, including swing confirmation, are prefix-local."""
    if len(bars)<WARMUP:return {"bias":"neutral","guard":"insufficient_warmup","structure":None,"targets":[],"score":0,"coverage":0}
    history=bars[-180:]
    structure=confirmed if confirmed is not None else confirmed_structure(history)
    liq=liquidity_context(history,structure)
    tf,details=timeframe_context(bars[-800:])
    if structure and any(v==-structure["side"] for v in details.values()):tf=-structure["side"]
    factors={"structure":structure["side"] if structure else 0,"liquidity":liq["side"],"timeframes":tf,"intermarket":None,"learning":None}
    result=policy(factors,structure,liq["targets"],True)
    targets=sorted(liq["targets"],key=lambda t:t["distance_pct"])
    return {"bias":result["decision"],"guard":result["guard"],"structure":structure,"targets":targets[:3],
            "score":result["score"],"coverage":result["coverage"],"timeframes":details,"factors":factors}

def replay_step(bars,start,index,strategy="structure_target_v1"):
    # Return no future bars, target outcomes, future lengths or extrema.
    # The caller chooses the next index; there is no client-trusted outcome.
    if strategy not in STRATEGIES or start<0 or start>=len(bars) or index<0 or index>=MAX_STEPS:raise ValueError("Invalid replay cursor")
    i=start+index
    if i>=len(bars):return {"state":"end","index":index}
    prefix=bars[:i+1];visible=prefix[-90:];analysis=thesis(prefix)
    events=structure_events(prefix[-180:]);zones=gap_zones(prefix[-180:])
    simulation=simulate(prefix,start,len(prefix),strategy,allow_terminal_pending=True)
    journal=[{"direction":t["direction"],"generated_at":t["generated_at"],"entry_date":t["state"].get("entry_date"),"exit_date":t["state"].get("last_date"),"net_pnl_usd":t["net_pnl_usd"],"reason":t["state"].get("reason")} for t in simulation["trades"]]
    visible_sim={"strategy":strategy,"realized_equity":round(simulation["equity"],2),"signals":simulation["signals"],"cancelled":simulation["cancelled"],"unresolved":simulation["unresolved"],"journal":journal,"active":simulation["active"]}
    return {"state":"ready","version":VERSION,"index":index,"as_of":prefix[-1]["datetime"],
            "bars":visible,"analysis":analysis,"events":events[-8:],"zones":zones[-8:],"simulation":visible_sim,
            "methodology":"Completed daily price-only replay. Macro, news, learned models and unavailable historical peers are not backfilled. No future candles included."}

def simulation_thesis(bars,i,cache):
    """Compute only potentially directional prefixes, once per shared segment.

    Neutral without confirmed structure is guaranteed by policy. This
    shortcut changes neither the policy nor the detailed interactive thesis.
    Cache scope is one immutable bar sequence and one evaluation segment.
    """
    if i not in cache:
        if i+1<WARMUP:
            cache[i]=None
        else:
            structure=confirmed_structure(bars[max(0,i-179):i+1])
            cache[i]=thesis(bars[:i+1],confirmed=structure) if structure else None
    return cache[i]

def simulate(bars,first,last,strategy="structure_target_v1",allow_terminal_pending=False,analysis_cache=None):
    """Non-overlapping positions, close t decision, next bar open entry.
    The test segment starts flat and does not force close at an arbitrary
    terminal price; unresolved positions are explicitly counted.
    """
    equity=STARTING_CASH;trades=[];active=None;cancelled=0;signals=0
    cache={} if analysis_cache is None else analysis_cache
    for i in range(first,last):
        b=bars[i];now=datetime.fromisoformat(b["datetime"]).replace(tzinfo=timezone.utc)
        if active:
            change=fill(active,[b],now,equity,0)
            if change:
                active.update(change)
                if active["status"]=="closed":
                    equity+=float(active["net_pnl_usd"]);trades.append(active);active=None
                elif active["status"]=="cancelled":cancelled+=1;active=None
        if active:continue
        # Fixed historical evaluation reserves the last HORIZON bars for exits.
        # Interactive replay cannot know its ultimate endpoint; it allows pending trades.
        if not allow_terminal_pending and i+HORIZON>=last:continue
        t=simulation_thesis(bars,i,cache)
        if not t or t["bias"]=="neutral" or not t["structure"] or not t["targets"]:continue
        if strategy=="displacement_v1":
            events=structure_events(bars[max(0,i-179):i+1])
            if not events or events[-1]["side"]!=t["structure"]["side"] or not (events[-1]["displacement"] or {}).get("strong"):continue
        signals+=1
        active={"id":b["datetime"],"status":"pending","strategy":strategy,"direction":t["bias"],"generated_at":b["datetime"],
                "stop":t["structure"]["invalidation"],"target":t["targets"][0]["level"],"state":{},"thesis":t}
    return {"trades":trades,"equity":equity,"cancelled":cancelled,"signals":signals,"unresolved":int(active is not None),"active":({"status":active["status"],"direction":active["direction"],"generated_at":active["generated_at"],"stop":active["stop"],"target":active["target"],"entry_price":active["state"].get("entry_price"),"entry_date":active["state"].get("entry_date")} if active else None)}

@ttl_cache(seconds=300)
async def get_replay(asset,date,index,strategy="structure_target_v1"):
    now=datetime.now(timezone.utc)
    bars=clean_bars(await get_stored_bars(asset),now)[-1800:]
    start=next((i for i,b in enumerate(bars) if b["datetime"]>=date),None)
    if start is None:return {"state":"end","index":index}
    if start<WARMUP-1:return {"state":"insufficient_warmup","index":index,"earliest_start":bars[WARMUP-1]["datetime"] if len(bars)>=WARMUP else None}
    import asyncio
    return await asyncio.to_thread(replay_step,bars,start,index,strategy)

@ttl_cache(seconds=300)
async def replay_range(asset):
    bars=clean_bars(await get_stored_bars(asset),datetime.now(timezone.utc))[-1800:]
    return {"asset":asset,"earliest_start":bars[WARMUP-1]["datetime"] if len(bars)>=WARMUP else None,"latest":bars[-1]["datetime"] if bars else None,"max_steps":MAX_STEPS,
            "resolution":"daily","observations":len(bars)}
