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
