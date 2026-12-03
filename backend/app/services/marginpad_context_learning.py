"""Separate daily derivatives-context specialist evaluation, with causal labels.

Only collected snapshots enter training; no historical derivatives archive
fabricated. Predictions remain shadow research, not alert inputs.
"""
from datetime import timedelta
from statistics import mean
from app.services import marginpad_service as mp,marginpad_derivatives as derivatives
from app.services.tickerall_service import parse
from app.services.continuous_learning_service import digest

VERSION="marginpad-context-specialists-v1"

def contexts(snapshot):
    def values(name):return snapshot.get(name,{}).get("values",{}) if snapshot.get(name,{}).get("state")=="observed" else {}
    out={}
    v=values("long-short")
    if "btc_long_pct" in v:out["positioning"]="long_crowded" if v["btc_long_pct"]>=65 else "short_crowded" if v["btc_long_pct"]<=35 else "balanced"
    v=values("liquidations")
    if "btc_long_usd" in v and "btc_short_usd" in v and v["btc_long_usd"]+v["btc_short_usd"]>0:
        ratio=v["btc_long_usd"]/(v["btc_long_usd"]+v["btc_short_usd"])
        out["liquidation"]="long_flush" if ratio>=.7 else "short_flush" if ratio<=.3 else "mixed"
    v=values("funding").get("btc_fields",{})
    for k in ("funding","rate","fundingRate"):
        if k in v:
            out["funding"]="positive" if v[k]>0 else "negative" if v[k]<0 else "zero";break
    return out

def fit(rows,bars):
    ordered=sorted(bars,key=lambda x:parse(x["datetime"]))
    examples=[]
    for row in sorted(rows,key=lambda x:parse(x["frozen_at"])):
        t=parse(row["frozen_at"]);context=contexts(row["artifact"]["snapshots"])
        if not context:continue
        # First completed NAS100 close after the snapshot; one-hour contiguous
        # return after that observation. No use of a bar beginning before freeze.
        tail=[b for b in ordered if t<=parse(b["datetime"])<=t+timedelta(hours=6)]
        if len(tail)<5:continue
        x=tail[:5];times=[parse(b["datetime"]) for b in x]
        if any(b-a!=timedelta(minutes=15) for a,b in zip(times,times[1:])):continue
        examples.append({"context":context,"start":times[0].isoformat(),"end":(times[-1]+timedelta(minutes=15)).isoformat(),"up":int(x[-1]["close"]>x[0]["close"])})
    cut=int(len(examples)*.7);train=examples[:cut];holdout=examples[cut:]
    tables={}
    for e in train:
        for k,v in e["context"].items():
            b=tables.setdefault(k,{}).setdefault(v,{"n":0,"wins":0});b["n"]+=1;b["wins"]+=e["up"]
    scores={}
    for k,table in tables.items():
        pairs=[]
        for e in holdout:
            if train and parse(e["start"])<=parse(train[-1]["end"]):continue
            b=table.get(e["context"].get(k))
            if b and b["n"]>=10:pairs.append(((b["wins"]+2)/(b["n"]+4),e["up"]))
        scores[k]={"samples":len(pairs),"brier":mean((p-y)**2 for p,y in pairs) if pairs else None}
    return {"version":VERSION,"examples":len(examples),"training_examples":len(train),"training_hash":digest(train),"scores":scores,"state":"research_review" if len(train)>=40 and any(v["samples"]>=20 and v["brier"]<.25 for v in scores.values()) else "collecting_or_no_edge","automatic_promotion":False,"scope":"BTC context predicting NAS100 direction, not target-success accuracy. OI and cluster training pending verified units/history."}

def report():
    if not mp.enabled():return {"state":"disabled","examples":0,"scores":{}}
    rows=mp.scoped("broker_learning_cohorts","frozen_at,artifact").eq("version",derivatives.VERSION).order("frozen_at",desc=True).limit(180).execute().data
    return fit(rows,mp.rows("M15",12000))
