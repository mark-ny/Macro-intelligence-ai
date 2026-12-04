"""Causal adaptive-exit research variant, separate from validated signal rules."""
from math import isfinite
from statistics import mean
from datetime import timedelta
from app.services.tickerall_service import parse

VERSION="native-atr-structural-exits-v1"

def levels(bars,i,event):
    """Completed contiguous 15m true range; do not cross invalidation or target."""
    if i<14:return None
    window=bars[i-14:i+1]
    if len(window)!=15 or any(parse(b["datetime"])-parse(a["datetime"])!=timedelta(minutes=15) for a,b in zip(window,window[1:])):return None
    tr=[max(b["high"]-b["low"],abs(b["high"]-a["close"]),abs(b["low"]-a["close"])) for a,b in zip(window,window[1:])]
    atr=mean(tr);side=event["side"];entry=float(event["entry"])
    structural=side*(entry-float(event["stop"]));available=side*(float(event["target"])-entry)
    if side not in (-1,1) or not all(isfinite(x) and x>0 for x in (atr,entry,structural,available)):return None
    risk=max(structural,1.2*atr)
    if risk>2*structural:return None
    # Include the conservative 5bps each way cost floor when setting a
    # minimum reward/risk. Actual observed spread may make results worse.
    floor=.001*entry;minimum=1.5*(risk+floor)+floor
    desired=max(minimum,2*risk)
    if available<minimum:return None
    reward=min(available,desired)
    return {"stop":entry-side*risk,"target":entry+side*reward,"atr":atr,"planned_gross_r":reward/risk,"version":VERSION}
