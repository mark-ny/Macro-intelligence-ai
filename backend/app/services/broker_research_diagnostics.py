"""Bounded, read-only research diagnostics; never submits orders."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_FLOOR
from math import isfinite
import random
from app.services import tickerall_service as feed
from app.database import get_supabase

def position_size(equity, risk_pct, entry, stop, contract_size, lot_step, min_lot, max_lot, cost_per_lot):
    """USD account / USD-quoted instrument only. Specifications are operator inputs."""
    values = [equity, risk_pct, entry, stop, contract_size, lot_step, min_lot, max_lot, cost_per_lot]
    if not all(isfinite(v) for v in values) or min(values[:8]) <= 0 or cost_per_lot < 0 or risk_pct > 2 or entry == stop or max_lot < min_lot:
        raise ValueError("Invalid risk inputs")
    e, r, p, s, c, step, minimum, maximum, costs = map(lambda v: Decimal(str(v)), values)
    budget = e * r / 100
    loss = abs(p-s)*c + costs
    lots = (min(budget/loss, maximum)/step).to_integral_value(rounding=ROUND_FLOOR)*step
    if lots < minimum:
        lots = Decimal(0)
    return {"lots":float(lots),"planned_loss_usd":float(lots*loss),"risk_budget_usd":float(budget),
            "notional_usd":float(lots*c*p),"loss_per_lot_usd":float(loss),
            "direction":"long" if entry>stop else "short","specifications":"operator_supplied_unverified"}

def coverage(bars, seconds, now):
    """Report discontinuities, not missing-market claims: weekends/closures may be legitimate."""
    if seconds <= 0: raise ValueError("Invalid timeframe")
    stamps = [feed.parse(b["datetime"]) for b in bars]
    if any(t.tzinfo is None for t in stamps) or any(b<=a for a,b in zip(stamps,stamps[1:])):
        raise ValueError("Unordered or duplicate bars")
    gaps = []
    for a,b in zip(stamps,stamps[1:]):
        delta = (b-a).total_seconds()
        if delta != seconds:
            gaps.append({"after":a.isoformat(),"before":b.isoformat(),"elapsed_seconds":delta,
                         "possible_missing_intervals":max(0,int(delta//seconds)-1)})
    age = (now-stamps[-1]).total_seconds()-seconds if stamps else None
    return {"bars":len(stamps),"discontinuities":len(gaps),"recent_gaps":gaps[-20:],
            "latest_completed_age_seconds":max(0,age) if age is not None else None,
            "state":"no_data" if age is None else "aged" if age>seconds*3 else "recent",
            "session_calendar_verified":False}

def replay(symbol, frame, cursor):
    if not feed.configured() or symbol not in feed.symbols() or frame not in ("M15","H1","H4"):
        raise ValueError("Configured Gold M15/H1/H4 required")
    if cursor.tzinfo is None or cursor>feed.now():
        raise ValueError("Timezone-aware non-future cursor required")
    # A bar is visible only when its close is at or before the cursor.
    cutoff=cursor-timedelta(seconds=feed.FRAMES[frame])
    q=feed.filt(get_supabase().table("broker_candles").select("bar_start,open,high,low,close,spread"),symbol,frame)
    rows=q.lte("bar_start",feed.iso(cutoff)).order("bar_start",desc=True).limit(160).execute().data
    bars=[]
    for row in reversed(rows):
        t=feed.parse(row["bar_start"])
        if t>cutoff: raise ValueError("Unexpected future bar")
        vals={k:feed.finite(row[k]) for k in ("open","high","low","close")}
        if min(vals.values())<=0 or not vals["low"]<=min(vals["open"],vals["close"])<=max(vals["open"],vals["close"])<=vals["high"]:
            raise ValueError("Invalid stored bar")
        bars.append({"datetime":t.isoformat(),**vals})
    return {"symbol":symbol,"timeframe":frame,"cursor":cursor.isoformat(),"bars":bars,
            "coverage":coverage(bars,feed.FRAMES[frame],cursor),
            "methodology":"Completed bars only; no future outcomes, no orders, no vintage guarantee"}

def block_bootstrap(returns, seed=1518):
    """Conditional historical resampling of additive net returns, not a probability forecast."""
    if len(returns)<100 or not all(isfinite(x) for x in returns):
        return {"state":"insufficient_observations"}
    data=list(returns[-2400:]); n=len(data); block=10
    rng=random.Random(seed); totals=[]; drawdowns=[]
    for _ in range(200):
        equity=peak=dd=0.0
        for i in range(0,n,block):
            start=rng.randrange(n-block+1)
            for x in data[start:start+min(block,n-i)]:
                equity+=x; peak=max(peak,equity); dd=max(dd,peak-equity)
        totals.append(equity);drawdowns.append(dd)
    totals.sort();drawdowns.sort()
    return {"state":"historical_resampling","observations":n,"paths":200,"block_size":block,
            "net_p05_pct":round(totals[9],6),"net_median_pct":round(totals[99],6),
            "drawdown_p95_pct":round(drawdowns[189],6),
            "negative_path_fraction":sum(x<0 for x in totals)/200}

def synchronized_replay(symbol,cursor):
    """One causal clock for three broker-native chart windows."""
    if cursor.tzinfo is None or cursor>feed.now():raise ValueError("Invalid replay cursor")
    return {"symbol":symbol,"cursor":cursor.isoformat(),
        "frames":{frame:replay(symbol,frame,cursor) for frame in ("M15","H1","H4")},
        "methodology":"Shared UTC cursor; only completed native bars; no vintage guarantee."}

def portfolio_risk(state,paused,as_of):
    from app.services.gold_broker_paper import RISK,MAX_NOTIONAL,DAILY_LOSS,GAP
    equity=state["equity"];start=state["day_start_equity"];active=state.get("active")
    floor=start*(1-DAILY_LOSS)
    budget_current=state.get("day")==as_of.date().isoformat()
    mark_fresh=False;mark_pnl=None
    if active:
        mark_fresh=0<=(as_of-feed.parse(active["last_observed_at"])).total_seconds()<=GAP
        if mark_fresh and isfinite(active["unrealized_pnl"]):mark_pnl=active["unrealized_pnl"]
    marked=equity+(mark_pnl or 0) if not active or mark_pnl is not None else None
    planned=active["risk_usd"] if active else 0.
    notional=active["entry"]*active["units"] if active else 0.
    return {"as_of":as_of.isoformat(),"paused":paused,"active_positions":int(bool(active)),
        "realized_equity":equity,"marked_equity":marked,"mark_fresh":mark_fresh if active else None,
        "entry_notional_usd":notional,"planned_risk_usd":planned,
        "entry_notional_pct":100*notional/equity if equity>0 else None,
        "planned_risk_pct":100*planned/equity if equity>0 else None,
        "budget_day":state.get("day"),"daily_loss_floor":floor if budget_current else None,"remaining_marked_loss_budget":max(0,marked-floor) if marked is not None and budget_current else None,
        "limits":{"risk_pct":RISK*100,"notional_pct":MAX_NOTIONAL*100,"daily_loss_pct":DAILY_LOSS*100},
        "coverage_unknown_count":state.get("unknown",0),
        "state":"stale_mark" if active and not mark_fresh else "paused" if paused else "budget_day_not_current" if not budget_current else "daily_guard" if marked is not None and marked<=floor else "observed",
        "methodology":"Virtual single-instrument exposure only. Planned risk is not maximum loss; stale marks and unknown coverage are not zero P&L."}

def journal_summary(rows):
    """Bounded recent terminal events, never a lifetime portfolio claim."""
    groups={};known=unknown=wins=target_wins=0;total=0.;r_values=[];seen=set()
    for row in rows[:200]:
        p=row["payload"];kind=row["kind"]
        if kind not in ("closed","coverage_unknown") or row["event_id"] in seen:continue
        seen.add(row["event_id"])
        pnl=p.get("pnl");risk=p.get("risk_usd")
        valid=kind=="closed" and isinstance(pnl,(int,float)) and isfinite(pnl)
        r=pnl/risk if valid and isinstance(risk,(int,float)) and isfinite(risk) and risk>0 else None
        key=(str(p.get("model","unknown")),str(p.get("entry_regime","unrecorded")))
        b=groups.setdefault(key,{"model":key[0],"regime":key[1],"outcomes":0,"known":0,"wins":0,"unknown":0,"known_pnl":0.})
        b["outcomes"]+=1
        if valid:
            known+=1;wins+=int(pnl>0);target_wins+=int(pnl>0 and p.get("reason")=="target");total+=pnl
            b["known"]+=1;b["wins"]+=int(pnl>0);b["known_pnl"]+=pnl
            if r is not None:r_values.append(r)
        else:unknown+=1;b["unknown"]+=1
    n=known+unknown
    return {"outcomes":n,"known":known,"unknown":unknown,"positive_net_outcomes":wins,
        "target_wins":target_wins,"target_success_rate":target_wins/n if n else None,
        "known_net_pnl_usd":round(total,6),"mean_known_r":sum(r_values)/len(r_values) if r_values else None,
        "r_samples":len(r_values),"groups":list(groups.values()),"sample_limit":200,
        "methodology":"Recent terminal virtual events only; unknown outcomes count against target success, but no invented P&L; not policy-specific validation."}
