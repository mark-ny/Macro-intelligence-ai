"""Entry timing research; choose only on development data, then freeze.

Delays are measured in completed native M15 bars, not guessed tick paths.
A setup touched at either invalidation or target before entry is discarded.
The original 12-bar horizon is unchanged. No alert policy changes.
"""
from app.services.continuous_learning_service import digest

VERSION="native-entry-timing-v1"

def fit(bars,events,rule,split):
    from app.services import gold_broker_learning as engine
    first=96;span=(split-first)//3
    if span<50:return None,{"state":"insufficient_development"}
    folds=[(first+i*span,first+(i+1)*span) for i in range(3)]
    candidates=[]
    for delay in (1,2):
        variant={**rule,"entry_delay_bars":delay}
        results=[engine.simulate(bars,events,variant,a,z) for a,z in folds]
        base=[engine.simulate(bars,events,rule,a,z) for a,z in folds]
        eligible=all(x["trades"]>=3 and y["trades"]>=3 and not x["unresolved"] and not y["unresolved"] and x["net_sum_pct"]>max(0,y["net_sum_pct"]) for x,y in zip(results,base))
        candidates.append({"rule":variant,"eligible":eligible,"worst_improvement":min(x["net_sum_pct"]-y["net_sum_pct"] for x,y in zip(results,base))})
    ranked=sorted(candidates,key=lambda x:(x["eligible"],x["worst_improvement"]),reverse=True)
    if not ranked[0]["eligible"]:return None,{"state":"no_stable_delay","development":ranked}
    artifact={"version":VERSION,"rule":ranked[0]["rule"],"incumbent":rule}
    artifact["hash"]=digest(artifact)
    return artifact,{"state":"frozen_for_forward","development":ranked,"holdout":compare(artifact,bars,events,split,len(bars))}

def compare(artifact,bars,events,start,end):
    from app.services import gold_broker_learning as engine
    if artifact.get("version")!=VERSION or artifact.get("hash")!=digest({k:v for k,v in artifact.items() if k!="hash"}):raise ValueError("Invalid entry timing artifact")
    rule=artifact["rule"];base=artifact["incumbent"]
    if rule.get("entry_delay_bars") not in (1,2) or base not in engine.GRID or {k:v for k,v in rule.items() if k!="entry_delay_bars"}!=base:raise ValueError("Invalid delay rule")
    a=engine.simulate(bars,events,rule,start,end);b=engine.simulate(bars,events,base,start,end)
    return {"state":"review_only" if a["trades"]>=10 and b["trades"]>=10 and not a["unresolved"] and not b["unresolved"] and a["net_sum_pct"]>max(0,b["net_sum_pct"]) else "no_demonstrated_improvement","candidate":a,"incumbent":b,"delay_bars":rule["entry_delay_bars"],"automatic_promotion":False}
