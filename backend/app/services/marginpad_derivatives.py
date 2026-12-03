"""Bounded, timestamped cross-market derivatives snapshots; never synthesize NQ funding."""
import asyncio
from math import log1p
from datetime import timedelta,datetime,timezone
from app.services import marginpad_service as mp
from app.config import get_settings
from app.database import get_supabase

VERSION="marginpad-crypto-context-v1"
FIELDS=("funding","open-interest","long-short","liquidations","clusters")
def timestamp(v):
    return datetime.fromtimestamp(mp.number(v)/1000,timezone.utc)
def summary(name,p,now):
    if name=="clusters":
        if p.get("symbol")!="BTC" or p.get("model") is not True:raise mp.MarginError("ClusterIdentityMismatch")
        t=timestamp(p["updatedAt"]);data=[]
        for row in p.get("clusters",[])[:1000]:
            price=mp.number(row["price"]);size=mp.number(row["est_notional"])
            if price>0 and size>=0 and row["side"] in ("long_liquidated","short_liquidated"):data.append({"price":price,"side":row["side"],"est_notional":size})
        data=sorted(data,key=lambda x:x["est_notional"],reverse=True)[:30]
        value={"estimated_clusters":data}
    else:
        if p.get("ok") is not True or not isinstance(p.get("data"),dict):raise mp.MarginError("InvalidEnvelope")
        d=p["data"];t=timestamp(d["ts"]);coins=d.get("coins",[])
        if not isinstance(coins,list):raise mp.MarginError("InvalidCoinRows")
        btc=next((r for r in coins if r.get("s")=="BTC"),None)
        if name=="long-short":
            value={"btc_long_pct":mp.number(btc["longPct"]),"btc_short_pct":mp.number(btc["shortPct"])} if btc else {}
            if value and not all(0<=v<=100 for v in value.values()):raise mp.MarginError("InvalidRatio")
        elif name=="liquidations":
            value={"btc_long_usd":mp.number(btc["long"]),"btc_short_usd":mp.number(btc["short"])} if btc else {}
            if any(v<0 for v in value.values()):raise mp.MarginError("InvalidLiquidation")
            # exact NAS100 row only; never substitute US100/QQQ.
            nq=next((r for r in coins if r.get("s")==mp.symbol()),None)
            if nq:
                n={"index_long_usd":mp.number(nq["long"]),"index_short_usd":mp.number(nq["short"])}
                if all(v>=0 for v in n.values()):value.update(n)
        else:
            # Preserve only finite documented/observed numeric fields, with
            # names intact until unit and schema verification is possible.
            value={"btc_fields":{k:mp.number(v) for k,v in btc.items() if type(v) in (float,int) and k in ("funding","rate","oi","oiUsd","oi_usd","price","fundingRate","openInterest","openInterestUsd")}} if btc else {}
            if not value.get("btc_fields"):value={}
    age=(now-t).total_seconds()
    if not -30<=age<=3600:raise mp.MarginError("StaleDerivativeSnapshot")
    return {"state":"observed" if value else "unavailable","as_of":t.isoformat(),"scope":"BTC crypto context" if name!="liquidations" else "BTC and exact matching NAS100 perpetual liquidations (not CME)","values":value}

def specialists(snapshot):
    out={}
    for name in FIELDS:
        row=snapshot.get(name,{})
        out[name]={"state":row.get("state","missing"),"as_of":row.get("as_of"),"scope":row.get("scope"),"values":row.get("values",{})}
    return out

async def collect():
    if not mp.enabled() or not get_settings().marginpad_derivatives_enabled:return {"state":"disabled","asset_errors":{}}
    data={};errors={}
    for name in FIELDS:
        try:data[name]=summary(name,await mp.get("/api/v1/"+name,{"symbol":"BTC"}),mp.now())
        except Exception as exc:
            errors[name]=str(exc) if isinstance(exc,mp.MarginError) else type(exc).__name__
            data[name]={"state":"unavailable","values":{}}
    # One immutable snapshot per UTC day. Reuse private cohort JSON storage.
    t=mp.now()
    if any(v["state"]=="observed" for v in data.values()):
        await asyncio.to_thread(lambda:get_supabase().table("broker_learning_cohorts").upsert({"dataset":mp.dataset(),"symbol":mp.symbol(),"version":VERSION,"observation_date":t.date().isoformat(),"frozen_at":t.isoformat(),"artifact":{"snapshots":data},"historical":{"provider":"marginpad","scope":"cross_market_crypto_context"}},on_conflict="dataset,symbol,version,observation_date",ignore_duplicates=True).execute())
    return {"state":"sampled" if not errors else "partial","fields":{k:v["state"] for k,v in data.items()},"asset_errors":errors}

def report():
    if not mp.enabled():return {"state":"disabled","snapshots":{}}
    rows=mp.scoped("broker_learning_cohorts","frozen_at,artifact").eq("version",VERSION).order("frozen_at",desc=True).limit(1).execute().data
    if not rows:return {"state":"collecting","snapshots":{}}
    return {"state":"stored_context","frozen_at":rows[0]["frozen_at"],"snapshots":specialists(rows[0]["artifact"]["snapshots"]),"methodology":"Crypto context only; clusters are estimates, missing values remain unavailable; no inferred Nasdaq OI/funding."}
