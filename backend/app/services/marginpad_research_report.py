"""Bounded, descriptive price acceptance and hypothetical shock research."""
from math import isfinite
from app.services import marginpad_service as mp,marginpad_learning as native

def profile(bars,bins=24):
    if len(bars)<20:return {"state":"insufficient_bars","bins":[]}
    lo=min(float(b["low"]) for b in bars);hi=max(float(b["high"]) for b in bars)
    if not 0<lo<hi or not all(isfinite(float(b[k])) and lo<=float(b[k])<=hi for b in bars for k in ("open","high","low","close")):return {"state":"invalid_bars","bins":[]}
    step=(hi-lo)/bins
    values=[]
    for i in range(bins):
        a=lo+i*step;z=a+step
        values.append({"low":a,"high":z,"bar_intersections":sum(float(b["low"])<=z and float(b["high"])>=a for b in bars)})
    peak=max(values,key=lambda x:x["bar_intersections"])
    return {"state":"observed","bins":values,"peak":peak,"observations":len(bars),"methodology":"Time-price opportunity approximation: count completed candle ranges intersecting each band. Not traded volume, exact intrabar dwell time, or order-book liquidity."}

def scenarios(close):
    # Fixed symmetric hypothetical shock magnitudes, not economic predictions.
    if not isfinite(close) or close<=0:return []
    return [{"shock_pct":shock,"hypothetical_price":close*(1+shock/100),"unlevered_1000usd_long_change":1000*shock/100,"unlevered_1000usd_short_change":-1000*shock/100} for shock in (-2,-1,-.5,.5,1,2)]

def report():
    if not mp.enabled():return {"state":"disabled"}
    bars=mp.rows("M15",200);h=mp.rows("H1",80);four=mp.rows("H4",40)
    if not bars:return {"state":"collecting_history"}
    d=native.features({"M15":bars,"H1":h,"H4":four});last=d[2][-1]
    return {"state":"historical_research","as_of":bars[-1]["datetime"],"instrument":"MarginPad NAS100 index reference, not CME NQ","regime":{"alignment":{1:"bullish",0:"neutral",-1:"bearish"}[d[3][-1]],"volatility":"high" if last and last[-1] else "lower" if last else "unknown"},"price_acceptance":profile(bars),"scenarios":scenarios(float(bars[-1]["close"])),"methodology":"Research brief from actual stored completed price observations. Hypothetical shocks are symmetric sensitivity tests, not forecasts or recommendations."}
