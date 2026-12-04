"""Separate daily derivatives-context specialist evaluation, with causal labels.

Only collected snapshots enter training; no historical derivatives archive
fabricated. Predictions remain shadow research, not alert inputs.
"""
from datetime import timedelta
from bisect import bisect_left
import asyncio
from app.database import get_supabase
from statistics import mean
from app.services import marginpad_service as mp,marginpad_derivatives as derivatives
from app.services.tickerall_service import parse
from app.services.continuous_learning_service import digest

VERSION="marginpad-context-specialists-v2"

def observed_snapshot(snapshot,frozen):
    """Use only timestamped, recent inputs actually available at freeze."""
    safe={}
    for name in derivatives.FIELDS:
        row=snapshot.get(name,{})
        if not isinstance(row,dict) or row.get("state")!="observed" or not isinstance(row.get("values"),dict):continue
        try:age=frozen-parse(row["as_of"])
        except (KeyError,TypeError,ValueError,OverflowError,AttributeError):continue
        if timedelta(0)<=age<=timedelta(hours=1):safe[name]=row
    return safe


def contexts(snapshot,previous=None):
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
    clusters=values("clusters").get("estimated_clusters",[])
    long=sum(x["est_notional"] for x in clusters if x["side"]=="long_liquidated");short=sum(x["est_notional"] for x in clusters if x["side"]=="short_liquidated")
    if long+short>0:out["estimated_cluster_skew"]="long_heavy" if long/(long+short)>=.65 else "short_heavy" if short/(long+short)>=.65 else "mixed"
    if previous:
        prior=previous.get("open-interest",{})
        current=values("open-interest").get("btc_fields",{})
        old=prior.get("values",{}).get("btc_fields",{}) if prior.get("state")=="observed" else {}
        for key in ("oiUsd","oi_usd","openInterestUsd"):
            if key in current and key in old and old[key]>0 and current[key]>0:
                delta=current[key]/old[key]-1
                out["open_interest"]="expanding" if delta>.01 else "contracting" if delta<-.01 else "flat";break
    return out

def fit(rows,bars):
    ordered=sorted(bars,key=lambda x:parse(x["datetime"]))
    stamps=[parse(b["datetime"]) for b in ordered]
    examples=[];previous=None;prior_time=None
    for row in sorted(rows,key=lambda x:parse(x["frozen_at"])):
        t=parse(row["frozen_at"]);snapshot=observed_snapshot(row["artifact"]["snapshots"],t)
        context=contexts(snapshot,previous if prior_time and t-prior_time<=timedelta(days=3) else None)
        previous=snapshot;prior_time=t
        if not context:continue
        # First completed NAS100 close after the snapshot; one-hour contiguous
        # return after that observation. No use of a bar beginning before freeze.
        start=bisect_left(stamps,t);x=ordered[start:start+5];times=stamps[start:start+5]
        if len(x)<5 or times[-1]>t+timedelta(hours=6):continue
        if any(b-a!=timedelta(minutes=15) for a,b in zip(times,times[1:])):continue
        examples.append({"context":context,"start":times[0].isoformat(),"end":(times[-1]+timedelta(minutes=15)).isoformat(),"up":int(x[-1]["close"]>x[0]["close"]),"return_pct":(x[-1]["close"]/x[0]["close"]-1)*100})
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
    # One-step contextual reward learning, not an exchange execution model.
    # All three hypothetical direction rewards are observed from the same
    # subsequent price move, net of a fixed 10bps round-trip cost.
    q={};updates=0
    for _ in range(4):
        for e in train:
            for name,value in e["context"].items():
                b=q.setdefault(name,{}).setdefault(value,[0.,0.,0.])
                for j,side in enumerate((-1,0,1)):
                    reward=side*e["return_pct"]-(.1 if side else 0.)
                    b[j]+=.12*(reward-b[j]);updates+=1
    net=[];exposed=0
    for e in holdout:
        if train and parse(e["start"])<=parse(train[-1]["end"]):continue
        votes=[]
        for k,v in e["context"].items():
            b=tables.get(k,{}).get(v)
            if b and b["n"]>=10:votes.append(q[k][v])
        if len(votes)<2:continue
        action=max(range(3),key=lambda j:(mean(x[j] for x in votes),j==1))-1
        exposed+=int(action!=0);net.append(action*e["return_pct"]-(.1 if action else 0.))
    reward_audit={"updates":updates,"weight_hash":digest(q),"holdout_samples":len(net),"exposed":exposed,"mean_net_pct":mean(net) if net else None,"methodology":"Contextual one-step reward learner; no sequential execution or policy promotion."}
    return {"version":VERSION,"examples":len(examples),"training_examples":len(train),"training_hash":digest(train),"scores":scores,"reward_learning":reward_audit,"weights":q,"state":"research_review" if len(train)>=40 and any(v["samples"]>=20 and v["brier"]<.25 for v in scores.values()) else "collecting_or_no_edge","automatic_promotion":False,"scope":"BTC context predicting NAS100 direction, not target-success accuracy. OI requires matching USD field and consecutive observed snapshots; cluster skew is estimated."}

def train():
    rows=mp.scoped("broker_learning_cohorts","frozen_at,artifact").eq("version",derivatives.VERSION).order("frozen_at",desc=True).limit(180).execute().data
    # Avoid expensive historical reads until sufficient context exists.
    if len(rows)<10:return {"state":"collecting_snapshots","examples":0,"snapshot_count":len(rows),"scores":{}}
    return fit(rows,mp.rows("M15",12000))

async def refresh():
    if not mp.enabled():return {"state":"disabled","asset_errors":{}}
    try:
        result=await asyncio.to_thread(train)
        if result.get("weights") and result["training_examples"]>=40:
            t=mp.now();artifact={"weights":result["weights"],"training_hash":result["training_hash"]}
            historical={k:v for k,v in result.items() if k!="weights"}
            await asyncio.to_thread(lambda:get_supabase().table("broker_learning_cohorts").upsert({"dataset":mp.dataset(),"symbol":mp.symbol(),"version":VERSION,"observation_date":t.date().isoformat(),"frozen_at":t.isoformat(),"artifact":artifact,"historical":historical},on_conflict="dataset,symbol,version,observation_date",ignore_duplicates=True).execute())
        return {"state":result["state"],"asset_errors":{}}
    except Exception as exc:return {"state":"failed","asset_errors":{"marginpad_context":type(exc).__name__}}

def report():
    if not mp.enabled():return {"state":"disabled","examples":0,"scores":{}}
    rows=mp.scoped("broker_learning_cohorts","historical").eq("version",VERSION).order("frozen_at",desc=True).limit(1).execute().data
    if rows:return rows[0]["historical"]
    return {"state":"collecting_snapshots","examples":0,"scores":{},"scope":"Daily context learning requires sufficient causal samples; no reconstructed historical funding/OI."}
