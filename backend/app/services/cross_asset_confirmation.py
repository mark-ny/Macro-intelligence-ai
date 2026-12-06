"""Descriptive Gold/NAS100 confirmation research, never a signal gate.
Only exact overlapping completed M15 intervals; no interpolation or dataset mixing.
Correlations are observed diagnostics, not causal or predictive evidence.
"""
from datetime import timedelta
from math import isfinite,sqrt
from app.services import tickerall_service as feed,marginpad_service as mp

def changes(bars,now):
    values={};bad=set()
    for b in bars[-600:]:
        try:
            t=feed.parse(b["datetime"]);c=float(b["close"])
            if not isfinite(c) or c<=0 or t+timedelta(minutes=15)>now:continue
            if t in values and values[t]!=c:bad.add(t)
            values[t]=c
        except (KeyError,TypeError,ValueError,AttributeError,feed.FeedError):continue
    for t in bad:values.pop(t,None)
    out={}
    for t,c in values.items():
        prev=values.get(t-timedelta(minutes=15))
        if prev:out[t]=100*(c/prev-1)
    return out

def compare(gold,nasdaq,now):
    a=changes(gold,now);b=changes(nasdaq,now)
    keys=sorted(a.keys()&b.keys())[-300:]
    n=len(keys)
    if n<30:return {"state":"insufficient_overlap","matched_intervals":n,"minimum":30,"research_only":True}
    x=[a[k] for k in keys];y=[b[k] for k in keys];xm=sum(x)/n;ym=sum(y)/n
    d=sqrt(sum((v-xm)**2 for v in x)*sum((v-ym)**2 for v in y))
    correlation=sum((u-xm)*(v-ym) for u,v in zip(x,y))/d if d else None
    same=sum(u*v>0 for u,v in zip(x,y));opposite=sum(u*v<0 for u,v in zip(x,y))
    return {"state":"observed_overlap","matched_intervals":n,"minimum":30,"pearson_return_correlation":correlation,"same_direction":same,"opposite_direction":opposite,"flat":n-same-opposite,"latest_completed_at":(keys[-1]+timedelta(minutes=15)).isoformat(),"research_only":True,"automatic_signal_confirmation":False,"methodology":"TickerAll Gold vs MarginPad NAS100 index; completed UTC M15 close-to-close intervals, descriptive only. No common exchange or executable quote claim."}

def report():
    from app.services import gold_broker_learning as gold
    if not feed.configured() or not gold.symbol() or not mp.enabled():return {"state":"provider_configuration_required","matched_intervals":0,"research_only":True}
    return compare(gold.read("M15",600),mp.rows("M15",600),feed.now())
