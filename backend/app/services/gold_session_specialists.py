"""Independent native Gold session/structure specialists. No execution.
Frozen development-only selection; paired untouched later windows.
No historical macro vintage claims. Missing native frames stay missing.
"""
import asyncio
from bisect import bisect_right
from collections import Counter
from datetime import date,timedelta
from math import isfinite
from statistics import mean
from zoneinfo import ZoneInfo
import numpy as np
from app.cache import clear_cache
from app.database import get_supabase
from app.services import gold_broker_learning as engine, tickerall_service as feed
from app.services.continuous_learning_service import digest
from app.services.intraday_models_service import patterns
from app.services.intraday_learning_service import SHAPE

VERSION="native-gold-session-specialists-v2"
CONTEXT_VERSION="native-gold-intermarket-context-v1"
FRAMES={"M5":4800,"M15":2400,"M30":1500,"H1":1200,"H4":500,"D1":120,"W1":40}
CONTEXT={"M5":96,"M15":96,"M30":24,"H1":24,"H4":24,"D1":12,"W1":8}
FORWARD=321
RETRAIN=640
HORIZON=8
NY=ZoneInfo("America/New_York")

def session(t):
    hour=t.astimezone(NY).hour
    return "asia" if hour>=19 or hour<2 else "london" if hour<8 else "new_york" if hour<16 else "transition"

def frame_context(frames):
    ends={}
    for frame in FRAMES:
        if frame=="M15":continue
        # Conservative extra lag on broker calendar bars; avoid incomplete
        # weekend/weekly observations and never interpolate missing bars.
        seconds=feed.FRAMES[frame]+(86400 if frame in ("D1","W1") else 0)
        ends[frame]=[feed.parse(b["datetime"])+timedelta(seconds=seconds) for b in frames.get(frame,[])]
    rows=[];coverage=Counter()
    for bar in frames["M15"]:
        at=feed.parse(bar["datetime"])+timedelta(minutes=15)
        context={}
        for frame,stamps in ends.items():
            j=bisect_right(stamps,at)-1
            seconds=feed.FRAMES[frame]
            stale=timedelta(seconds=seconds*(3 if frame in ("D1","W1") else 2))
            if j<2 or at-stamps[j]>stale:
                context[frame]=None;continue
            if any(not 0<(stamps[k]-stamps[k-1]).total_seconds()<=seconds*(4 if frame in ("D1","W1") else 1) for k in (j-1,j)):
                context[frame]=None;continue
            values=frames[frame];r=values[j]["close"]/values[j-2]["close"]-1
            threshold={"M5":.0005,"M30":.001,"H1":.0015,"H4":.0025,"D1":.004,"W1":.01}[frame]
            context[frame]=1 if r>threshold else -1 if r< -threshold else 0
            coverage[frame]+=1
        rows.append(context)
    return rows,dict(coverage)

def intermarket_at(at,snapshots):
    """Only snapshots actually observed before the decision are available."""
    eligible=[r for r in snapshots if feed.parse(r["frozen_at"])<=at]
    if not eligible:return None
    latest=max(eligible,key=lambda r:feed.parse(r["frozen_at"]))
    if at-feed.parse(latest["frozen_at"])>timedelta(days=3):return None
    values=latest["artifact"].get("values",{})
    votes=[]
    for key in ("DTWEXBGS","DGS10","DFII10"):
        change=values.get(key,{}).get("change")
        if isinstance(change,(int,float)) and isfinite(change):votes.append(-1 if change>0 else 1 if change<0 else 0)
    if len(votes)<2:return None
    total=sum(votes)
    return "gold_support" if total>0 else "gold_headwind" if total<0 else "mixed"

def events(frames,snapshots=()):
    bars=frames["M15"];native=engine.features(frames);ctx,coverage=frame_context(frames)
    result={}
    for i in range(23,len(bars)):
        if native[2][i] is None:continue
        items=patterns(bars[max(0,i-95):i+1])
        if not items:continue
        at=feed.parse(bars[i]["datetime"])+timedelta(minutes=15)
        prior=bars[i-20:i];lo=min(b["low"] for b in prior);hi=max(b["high"] for b in prior)
        loc=(bars[i]["close"]-lo)/max(hi-lo,1e-12)
        zone="discount" if loc<.5 else "premium"
        for p in items:
            side=p["side"];context=ctx[i]
            matches=sum(v==side for v in context.values() if v is not None)
            opposition=sum(v==-side for v in context.values() if v is not None)
            align="support" if matches>opposition else "oppose" if opposition>matches else "mixed"
            p.update({"session":session(at),"alignment":align,"range_zone":zone,
                      "regime":"volatile" if native[2][i][-1] else "normal",
                      "native_gate":native[3][i],"frame_votes":context,"intermarket":intermarket_at(at,snapshots)})
        result[i]=sorted(items,key=lambda p:(-p["rr"],p["model"]))
    return result,native,coverage

def outcome(bars,i,p,end,cost_factor=1.):
    if i+HORIZON>=end:return None
    side=p["side"];entry=bars[i+1]["open"];stop=p["stop"];target=p["target"]
    if side*(entry-stop)<=0 or side*(target-entry)<=0:return {"reason":"opening_invalidation","net":None,"last":i+1}
    # Explicit stop-first for ambiguous OHLC bars. Unknown coverage blocks qualification.
    for j in range(i+1,i+HORIZON+1):
        b=bars[j]
        if feed.parse(b["datetime"])-feed.parse(bars[j-1]["datetime"])!=timedelta(minutes=15):
            return {"reason":"coverage_unknown","net":None,"last":j}
        stopped=b["low"]<=stop if side==1 else b["high"]>=stop
        hit=b["high"]>=target if side==1 else b["low"]<=target
        if stopped:price=min(b["open"],stop) if side==1 else max(b["open"],stop);reason="stop"
        elif hit:price=target;reason="target"
        elif j==i+HORIZON:price=b["close"];reason="time_exit"
        else:continue
        net=side*(price/entry-1)*100-cost_factor*(engine.cost(bars[i+1])+engine.cost(b))
        return {"reason":reason,"net":float(net),"last":j}
    return None

def keys(p):
    model=p["model"];side=p["side"]
    base=(f"model|{model}",f"session|{model}|{p['session']}",
            f"regime|{model}|{p['regime']}",f"structure|{model}|{side}|{p['alignment']}|{p['range_zone']}")
    return base+(f"intermarket|{model}|{side}|{p['intermarket']}",) if p.get("intermarket") else base

def learn(bars,items,start,end,prior=None):
    # One chronological outcome per model per horizon; no repeated epoch
    # visits counted as unique observations. Separate context tables.
    tables={};mistakes=Counter();last={};examples=0
    for i,ps in items.items():
        if i<start or i+HORIZON>=end:continue
        for p in ps:
            model=p["model"]
            if i<=last.get(model,-1):continue
            r=outcome(bars,i,p,end)
            if not r:continue
            last[model]=r["last"]
            if r["net"] is None:
                mistakes[r["reason"]]+=1;continue
            examples+=1
            if r["net"]<0:mistakes[model+"|"+p["session"]+"|"+r["reason"]]+=1
            for k in keys(p):
                b=tables.setdefault(k,{"n":0,"sum":0.,"wins":0,"losses":0})
                b["n"]+=1;b["sum"]+=r["net"];b["wins"]+=int(r["net"]>0);b["losses"]+=int(r["net"]<0)
    # Retention is explicit research memory: do not double-count previously
    # seen bars. Only use old context when new examples are absent.
    retained=0
    for k,b in (prior or {}).items():
        if k not in tables:tables[k]=dict(b);retained+=1
    return tables,{"examples":examples,"mistakes":dict(mistakes),"retained_contexts":retained}

def score(p,tables):
    root=tables.get(keys(p)[0],{})
    if root.get("n",0)<8:return None
    base=root["sum"]/root["n"]
    groups=[tables[k] for k in keys(p)[1:] if k in tables and tables[k]["n"]>=4]
    if not groups:return None
    # Pooled shrinkage avoids treating sparse exact combinations as proof.
    estimates=[(b["sum"]+8*base)/(b["n"]+8) for b in groups]
    return float(mean([base,*estimates]))

def policy(items,tables,baseline=False):
    if baseline:return next((p for p in items if p["side"]==p["native_gate"]),None)
    ranked=[(score(p,tables),p) for p in items]
    ranked=[(s,p) for s,p in ranked if s is not None and s>0]
    return max(ranked,key=lambda x:(x[0],x[1]["rr"]))[1] if ranked else None

def evaluate(bars,items,tables,start,end,baseline=False,cost_factor=1.):
    i=start;returns=[];unknown=0;reasons=Counter();sessions={};missed=0
    while i+HORIZON<end:
        ps=items.get(i,[]);p=policy(ps,tables,baseline)
        if not p:
            missed+=int(bool(ps));i+=1;continue
        r=outcome(bars,i,p,end,cost_factor)
        if not r:i+=1;continue
        reasons[r["reason"]]+=1
        if r["net"] is None:
            unknown+=int(r["reason"]=="coverage_unknown")
        else:
            returns.append(r["net"]);b=sessions.setdefault(p["session"],{"trades":0,"net_pct":0.,"wins":0})
            b["trades"]+=1;b["net_pct"]+=r["net"];b["wins"]+=int(r["net"]>0)
        i=max(i+1,r["last"]+1)
    equity=np.r_[1.,np.cumprod(np.maximum(0,1+np.array(returns)/100))]
    dd=float(100*np.max(1-equity/np.maximum.accumulate(equity)))
    wins=sum(x for x in returns if x>0);loss=-sum(x for x in returns if x<0)
    return {"trades":len(returns),"unknown":unknown,"mean_net_pct":mean(returns) if returns else None,
            "net_pct":sum(returns),"drawdown_pct":dd,"profit_factor":wins/loss if loss else None,
            "win_rate":sum(x>0 for x in returns)/len(returns) if returns else None,
            "reasons":dict(reasons),"sessions":sessions,"abstained_setup_bars":missed}

def compare(bars,items,tables,start,end):
    c=evaluate(bars,items,tables,start,end);b=evaluate(bars,items,tables,start,end,True)
    stress=evaluate(bars,items,tables,start,end,False,2.)
    passed=(c["trades"]>=30 and b["trades"]>=10 and not c["unknown"] and not b["unknown"] and
            c["net_pct"]>max(0,b["net_pct"]) and c["drawdown_pct"]<=min(10,b["drawdown_pct"]) and
            (c["profit_factor"] or 0)>1.5 and stress["net_pct"]>0)
    return {"candidate":c,"incumbent":b,"cost_stress":stress,"status":"review_required" if passed else "no_demonstrated_edge","automatic_promotion":False}

def fit(frames,prior=None,snapshots=()):
    bars=frames["M15"];items,data,coverage=events(frames,snapshots);split=int(len(bars)*.7)
    tables,audit=learn(bars,items,23,split)
    result=compare(bars,items,tables,split,len(bars));result["status"]="historical_"+result["status"]
    q,meta=engine.replay_fit(data,bars,split,prioritized=True)
    old=engine.evaluate(data,bars,engine.qfit(data,bars,split),split,len(bars))
    result["prioritized_replay"]=engine.challenger_comparison(data,bars,q,old,split,len(bars),meta)
    # Previous frozen contexts are retained only if absent in current full
    # training; no overlapping example is added twice.
    full,full_audit=learn(bars,items,23,len(bars),(prior or {}).get("tables"))
    q,meta=engine.replay_fit(data,bars,len(bars),prioritized=True)
    oldq=engine.qfit(data,bars,len(bars))
    artifact={"version":VERSION,"tables":full,"q":q.tolist(),"incumbent_q":oldq.tolist(),"replay_meta":meta,
              "context":{f:frames[f][-CONTEXT[f]:] for f in FRAMES},"trained_through":bars[-1]["datetime"],
              "training_hash":digest(frames),"audit":full_audit,"context_snapshot_hash":digest(snapshots)}
    artifact["weight_hash"]=digest({"tables":full,"q":artifact["q"],"incumbent_q":artifact["incumbent_q"]})
    result.update({"coverage":coverage,"frame_counts":{f:len(frames[f]) for f in FRAMES},"development":audit,"training":full_audit,
                   "intermarket_training_contexts":sum(k.startswith("intermarket|") for k in full),"training_bars":split,"test_bars":len(bars)-split,"test_start":bars[split]["datetime"],
                   "test_end":bars[-1]["datetime"],"selection":"research_only_keep_incumbent"})
    return artifact,result

def forward(artifact,frozen,snapshots=()):
    merged={}
    for frame,ctx in artifact["context"].items():
        if not ctx:return None
        merged[frame]=ctx+engine.read(frame,4800 if frame=="M5" else 1200,ctx[-1]["datetime"],True)
    bars=merged["M15"];start=next((i for i,b in enumerate(bars) if feed.parse(b["datetime"])>feed.parse(frozen)),len(bars))
    if len(bars)-start<FORWARD:return None
    end=start+FORWARD;merged["M15"]=bars[:end]
    if digest({k:artifact[k] for k in ("tables","q","incumbent_q")})!=artifact["weight_hash"]:raise ValueError("FrozenWeightsChanged")
    items,data,coverage=events(merged,snapshots);q=np.asarray(artifact["q"]);oldq=np.asarray(artifact["incumbent_q"])
    if q.shape!=SHAPE or oldq.shape!=SHAPE or not np.isfinite(q).all() or not np.isfinite(oldq).all():raise ValueError("InvalidWeights")
    result=compare(merged["M15"],items,artifact["tables"],start,end)
    old=engine.evaluate(data,merged["M15"],oldq,start,end)
    result["prioritized_replay"]=engine.challenger_comparison(data,merged["M15"],q,old,start,end,artifact["replay_meta"])
    result.update({"coverage":coverage,"start":bars[start]["datetime"],"end":bars[end-1]["datetime"],
                   "evaluation_hash":digest(merged["M15"][start:end]),"selection":"review_only" if result["status"]=="review_required" else "retain_incumbent"})
    return result

def intermarket_snapshot():
    # Latest stored values are a prospective timestamped context snapshot,
    # not historical point-in-time vintages and not used to fit past trades.
    db=get_supabase();now=feed.now();out={}
    for series in ("DTWEXBGS","DGS10","DFII10"):
        rows=db.table("macro_observations").select("date,value,updated_at").eq("series",series).lt("date",now.date().isoformat()).order("date",desc=True).limit(2).execute().data
        if len(rows)==2:
            a,b=rows
            if (now.date()-date.fromisoformat(a["date"])).days<=7:
                out[series]={"date":a["date"],"change":float(a["value"])-float(b["value"]),"observed_at":feed.iso(now)}
    rows=db.table("market_prices").select("date,close").eq("asset","NQ").lt("date",now.date().isoformat()).order("date",desc=True).limit(2).execute().data
    if len(rows)==2 and (now.date()-date.fromisoformat(rows[0]["date"])).days<=7:
        out["QQQ_proxy"]={"date":rows[0]["date"],"change_pct":100*(float(rows[0]["close"])/float(rows[1]["close"])-1),"observed_at":feed.iso(now)}
    return {"values":out,"basis":"Timestamped observed USD broad index proxy, yields and QQQ; no backdated vintages or silver/DXY futures","historical_training":False}

def capture_context(db,sym):
    now=feed.now();snapshot=intermarket_snapshot()
    row={"dataset":feed.dataset(),"symbol":sym,"version":CONTEXT_VERSION,"observation_date":now.date().isoformat(),
         "frozen_at":feed.iso(now),"artifact":snapshot,"historical":{"scope":"observed_intermarket_context"}}
    # One immutable first observation per UTC date. Never overwrite a vintage.
    if snapshot["values"]:
        db.table("broker_learning_cohorts").upsert(row,on_conflict="dataset,symbol,version,observation_date",ignore_duplicates=True).execute()
    rows=db.table("broker_learning_cohorts").select("frozen_at,artifact").eq("dataset",feed.dataset()).eq("symbol",sym).eq("version",CONTEXT_VERSION).order("frozen_at",desc=True).limit(120).execute().data
    return rows,snapshot

LOCK=asyncio.Lock()
async def refresh():
    if not feed.configured() or not engine.symbol():return {"state":"disabled","asset_errors":{}}
    async with LOCK:
        try:
            db=get_supabase();sym=engine.symbol()
            snapshots,snapshot=await asyncio.to_thread(capture_context,db,sym)
            def query(fields="*"):
                return db.table("broker_learning_cohorts").select(fields).eq("dataset",feed.dataset()).eq("symbol",sym).eq("version",VERSION).order("frozen_at",desc=True)
            rows=await asyncio.to_thread(lambda:query().limit(1).execute().data);latest=rows[0] if rows else None
            if latest and latest["forward"] is None:
                r=await asyncio.to_thread(forward,latest["artifact"],latest["frozen_at"],snapshots)
                if r is None:return {"state":"collecting_forward","asset_errors":{}}
                await asyncio.to_thread(lambda:db.table("broker_learning_cohorts").update({"forward":r,"evaluated_at":feed.iso(feed.now())}).eq("id",latest["id"]).is_("evaluated_at","null").execute())
            frames=await asyncio.to_thread(lambda:{f:engine.read(f,n) for f,n in FRAMES.items()})
            bars=frames["M15"]
            if len(bars)<1200 or any(len(frames[f])<3 for f in FRAMES):return {"state":"collecting_history","asset_errors":{}}
            if feed.now()-feed.parse(bars[-1]["datetime"])>timedelta(days=4):return {"state":"stale_history","asset_errors":{}}
            if latest and sum(b["datetime"]>latest["artifact"]["trained_through"] for b in bars)<RETRAIN:return {"state":"awaiting_new_bars","asset_errors":{}}
            artifact,historical=await asyncio.to_thread(fit,frames,latest["artifact"] if latest else None,snapshots)
            historical["intermarket"]=snapshot
            historical["intermarket"]["snapshot_count"]=len(snapshots)
            row={"dataset":feed.dataset(),"symbol":sym,"version":VERSION,"observation_date":bars[-1]["datetime"][:10],
                 "frozen_at":feed.iso(feed.now()),"artifact":artifact,"historical":historical}
            await asyncio.to_thread(lambda:db.table("broker_learning_cohorts").upsert(row,on_conflict="dataset,symbol,version,observation_date",ignore_duplicates=True).execute())
            saved=await asyncio.to_thread(lambda:query("artifact").limit(1).execute().data)
            if not saved or saved[0]["artifact"].get("weight_hash")!=artifact["weight_hash"]:raise ValueError("ArtifactPersistenceMismatch")
            clear_cache();return {"state":"frozen_verified","asset_errors":{}}
        except Exception as exc:return {"state":"failed","asset_errors":{"gold_session_specialists":type(exc).__name__}}
